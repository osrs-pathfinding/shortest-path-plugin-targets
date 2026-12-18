package plugintargets;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.PrintWriter;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.ArrayList;
import java.util.List;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.atomic.AtomicInteger;
import shortestpath.WorldPointUtil;
import shortestpath.pathfinder.CollisionMap;
import shortestpath.pathfinder.PathStep;
import shortestpath.pathfinder.AStarPathfinder;
import shortestpath.pathfinder.AStarRoutingStaticProvider;
import shortestpath.pathfinder.SplitFlagMap;
import shortestpath.pathfinder.Targets;
import shortestpath.pathfinder.astar.RoutingStatic;
import shortestpath.pathfinder.PathfinderConfig;
import shortestpath.pathfinder.PathfinderResult;
import shortestpath.profiles.CompiledAccount;
import shortestpath.profiles.ProfileContext;
import shortestpath.profiles.Profiles;

/**
 * Routes to every point in a TSV ({@code x y z}) from one or more start tiles and writes one
 * result row per point: whether shortest-path reaches it, and if not, why it probably can't.
 *
 * <p>Statuses:
 * <ul>
 *   <li>{@code REACHED}: a route ends on the point from at least one start.</li>
 *   <li>{@code SNAPPED}: the point can't be stood on, and the route ends beside it instead, as the
 *   plugin does for a target on a counter or in a wall. Fine when the target is an object or NPC.</li>
 *   <li>{@code NO_MAP_DATA}: the point's whole 64x64 region is blocked on that plane, so the
 *   collision map has nothing there (instance coordinates, wrong plane, off the map).</li>
 *   <li>{@code BLOCKED_TILE}: the tile itself can't be stood on (a wall, object or water).</li>
 *   <li>{@code UNREACHABLE}: the tile is walkable but no route reaches it, which usually means a
 *   missing transport or wrong collision nearby.</li>
 * </ul>
 * Snapped rows also give the tile the route ends on and its distance from the point.
 */
public final class Checker {
    private static final int REGION_SIZE = 64;

    private Checker() { }

    public static void main(String[] args) throws Exception {
        Path in = Paths.get("build/points.tsv");
        Path out = Paths.get("build/results.tsv");
        String starts = "3222 3218 0";
        String profile = "maxed";
        int threads = Math.max(1, Runtime.getRuntime().availableProcessors() / 2);
        for (int i = 0; i < args.length; i++) {
            switch (args[i]) {
                case "--in": in = Paths.get(args[++i]); break;
                case "--out": out = Paths.get(args[++i]); break;
                case "--starts": starts = args[++i]; break;
                case "--profile": profile = args[++i]; break;
                case "--threads": threads = Integer.parseInt(args[++i]); break;
                default: throw new IllegalArgumentException("unknown argument " + args[i]);
            }
        }
        List<Integer> points = readPoints(in);
        List<Integer> startTiles = parseStarts(starts);
        run(points, startTiles, profile, threads, out);
    }

    static List<Integer> readPoints(Path in) throws IOException {
        List<Integer> points = new ArrayList<>();
        try (BufferedReader reader = Files.newBufferedReader(in, StandardCharsets.UTF_8)) {
            String line;
            boolean header = true;
            while ((line = reader.readLine()) != null) {
                if (header) {
                    header = false;
                    if (!line.equals("x\ty\tz")) {
                        throw new IllegalArgumentException(in + ": expected header x<TAB>y<TAB>z, got " + line);
                    }
                    continue;
                }
                if (line.isBlank()) {
                    continue;
                }
                String[] cells = line.split("\t");
                points.add(WorldPointUtil.packWorldPoint(
                    Integer.parseInt(cells[0]), Integer.parseInt(cells[1]), Integer.parseInt(cells[2])));
            }
        }
        return points;
    }

    static List<Integer> parseStarts(String starts) {
        List<Integer> tiles = new ArrayList<>();
        for (String start : starts.split(";")) {
            String[] parts = start.trim().split("\\s+");
            if (parts.length != 3) {
                throw new IllegalArgumentException("start must be 'x y z': " + start);
            }
            tiles.add(WorldPointUtil.packWorldPoint(
                Integer.parseInt(parts[0]), Integer.parseInt(parts[1]), Integer.parseInt(parts[2])));
        }
        return tiles;
    }

    /** The A* backend's static data, built once from the bundled resources and shared by all workers. */
    private static RoutingStatic routingStatic;

    private static void run(List<Integer> points, List<Integer> starts, String profile, int threads, Path out)
            throws Exception {
        // Each worker compiles its own accounts: a compiled config belongs to the thread that made it.
        ThreadLocal<List<CompiledAccount>> accounts = ThreadLocal.withInitial(() -> {
            List<CompiledAccount> compiled = new ArrayList<>();
            for (int start : starts) {
                compiled.add(Profiles.get(profile).setup(new ProfileContext(start, true)).compile());
            }
            return compiled;
        });
        routingStatic = new AStarRoutingStaticProvider(() -> new CollisionMap(SplitFlagMap.fromResources())).get();
        ExecutorService pool = Executors.newFixedThreadPool(threads);
        AtomicInteger done = new AtomicInteger();
        List<Future<String>> rows = new ArrayList<>();
        for (int point : points) {
            rows.add(pool.submit(() -> {
                String row = check(point, starts, accounts.get());
                int n = done.incrementAndGet();
                if (n % 50 == 0 || n == points.size()) {
                    System.err.println("[" + n + "/" + points.size() + "]");
                }
                return row;
            }));
        }
        Files.createDirectories(out.toAbsolutePath().getParent());
        try (PrintWriter writer = new PrintWriter(Files.newBufferedWriter(out, StandardCharsets.UTF_8))) {
            writer.println("x\ty\tz\tstatus\tstart\tclosest\tdistance\tms");
            for (Future<String> row : rows) {
                writer.println(row.get());
            }
        } finally {
            pool.shutdown();
        }
    }

    private static String check(int target, List<Integer> starts, List<CompiledAccount> accounts) {
        Attempt best = null;
        for (int i = 0; i < starts.size(); i++) {
            Attempt attempt = route(accounts.get(i).getConfig(), starts.get(i), target);
            if (best == null || attempt.betterThan(best)) {
                best = attempt;
            }
            if (attempt.reached && attempt.closest == target) {
                break;
            }
        }
        CollisionMap map = accounts.get(0).getConfig().getMap();
        String status;
        if (best.reached && best.closest == target) {
            status = "REACHED";
        } else if (best.reached) {
            status = "SNAPPED";
        } else if (regionEmpty(map, target)) {
            status = "NO_MAP_DATA";
        } else if (map.isBlocked(x(target), y(target), z(target))) {
            status = "BLOCKED_TILE";
        } else {
            status = "UNREACHABLE";
        }
        return String.join("\t",
            Integer.toString(x(target)), Integer.toString(y(target)), Integer.toString(z(target)),
            status,
            coordinate(best.start),
            best.closest == target ? "" : coordinate(best.closest),
            best.closest == target ? "0" : best.distance == Integer.MAX_VALUE ? "" : Integer.toString(best.distance),
            Long.toString(best.millis));
    }

    private static Attempt route(PathfinderConfig config, int start, int target) {
        long started = System.nanoTime();
        AStarPathfinder pathfinder = new AStarPathfinder(config, () -> routingStatic, null, start,
            Targets.at(Set.of(target)), null, config.getAStarHeuristicWeight(), config.prepareSailingCapability());
        pathfinder.run();
        PathfinderResult result = pathfinder.getResult();
        long millis = (System.nanoTime() - started) / 1_000_000;
        List<PathStep> steps = result.getPathSteps();
        int last = steps.isEmpty() ? start : steps.get(steps.size() - 1).getPackedPosition();
        // Reached includes a blocked target's route ending beside it; closest tells the two apart.
        boolean reached = result.isReached();
        int closest = reached ? last : WorldPointUtil.UNDEFINED;
        return new Attempt(start, reached, closest, distance(closest, target), millis);
    }

    /** Chebyshev distance on the same plane; planes apart count as 1000 per plane. */
    private static int distance(int a, int b) {
        if (a == WorldPointUtil.UNDEFINED) {
            return Integer.MAX_VALUE;
        }
        int d = Math.max(Math.abs(x(a) - x(b)), Math.abs(y(a) - y(b)));
        return d + 1000 * Math.abs(z(a) - z(b));
    }

    private static boolean regionEmpty(CollisionMap map, int point) {
        // Out-of-range regions alias onto other rows of the flag map, so check the bounds first.
        SplitFlagMap.RegionExtent extent = SplitFlagMap.getRegionExtents();
        int regionX = x(point) / REGION_SIZE;
        int regionY = y(point) / REGION_SIZE;
        if (regionX < extent.getMinX() || regionX > extent.getMaxX()
                || regionY < extent.getMinY() || regionY > extent.getMaxY()) {
            return true;
        }
        int baseX = x(point) / REGION_SIZE * REGION_SIZE;
        int baseY = y(point) / REGION_SIZE * REGION_SIZE;
        int z = z(point);
        for (int dx = 0; dx < REGION_SIZE; dx++) {
            for (int dy = 0; dy < REGION_SIZE; dy++) {
                if (!map.isBlocked(baseX + dx, baseY + dy, z)) {
                    return false;
                }
            }
        }
        return true;
    }

    private static int x(int p) { return WorldPointUtil.unpackWorldX(p); }
    private static int y(int p) { return WorldPointUtil.unpackWorldY(p); }
    private static int z(int p) { return WorldPointUtil.unpackWorldPlane(p); }

    private static String coordinate(int p) {
        return p == WorldPointUtil.UNDEFINED ? "" : x(p) + " " + y(p) + " " + z(p);
    }

    private static final class Attempt {
        final int start;
        final boolean reached;
        final int closest;
        final int distance;
        final long millis;

        Attempt(int start, boolean reached, int closest, int distance, long millis) {
            this.start = start;
            this.reached = reached;
            this.closest = closest;
            this.distance = distance;
            this.millis = millis;
        }

        boolean betterThan(Attempt other) {
            return reached && !other.reached || reached == other.reached && distance < other.distance;
        }
    }
}
