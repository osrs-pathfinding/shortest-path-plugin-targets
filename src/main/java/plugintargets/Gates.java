package plugintargets;

import java.io.IOException;
import java.io.PrintWriter;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Paths;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.BitSet;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import shortestpath.WorldPointUtil;
import shortestpath.PrimitiveIntHashMap;
import shortestpath.pathfinder.BankVisitState;
import shortestpath.pathfinder.CollisionMap;
import shortestpath.pathfinder.PathfinderConfig;
import shortestpath.pathfinder.TransportAvailability;
import shortestpath.profiles.Profiles;
import shortestpath.profiles.ProfileContext;
import shortestpath.transport.ResourceLoader;
import shortestpath.transport.Transport;

/**
 * Why a target can't be reached: the transports that stand between it and the ground an account
 * really reaches. Two floods from Lumbridge: one with the transports the account can use (`usable`),
 * one with every transport ignoring requirements (`all`). For a target `all` reaches, a backward
 * search from the target's area (walking, and every transport in reverse) stops at `usable` ground;
 * each transport it crosses there is a gate the account fails. A target `all` doesn't reach needs a
 * transport the plugin doesn't have.
 *
 * <p>Input: TSV of {@code x y z}. Output TSV: {@code x y z verdict origin destination type info}, one
 * row per gate, or one row with an empty gate when there is none.
 */
public final class Gates {
    private static final int START = WorldPointUtil.packWorldPoint(3222, 3218, 0);
    private static final int MAX_X = 8192, MAX_Y = 16384;

    private Gates() { }

    public static void main(String[] args) throws IOException {
        List<Integer> targets = Checker.readPoints(Paths.get(args[0]));
        String profile = args.length > 2 ? args[2] : "maxed";
        PathfinderConfig config = Profiles.get(profile).setup(new ProfileContext(START, true)).compile().getConfig();
        CollisionMap map = config.getMap();

        Map<Integer, Set<Transport>> all = ResourceLoader.transports();
        Map<Integer, Set<Transport>> usable = usableTransports(config);
        Set<String> usableKeys = new HashSet<>();
        usable.values().forEach(set -> set.forEach(t -> usableKeys.add(key(t))));

        BitSet usableReached = flood(map, usable);
        BitSet allReached = flood(map, all);
        Map<Integer, List<Transport>> into = new HashMap<>();
        for (Set<Transport> set : all.values()) {
            for (Transport t : set) {
                if (t.getDestination() != WorldPointUtil.UNDEFINED) {
                    into.computeIfAbsent(t.getDestination(), d -> new ArrayList<>()).add(t);
                }
            }
        }

        try (PrintWriter w = new PrintWriter(Files.newBufferedWriter(Paths.get(args[1]), StandardCharsets.UTF_8))) {
            w.println("x\ty\tz\tverdict\torigin\tdestination\ttype\tinfo");
            for (int target : targets) {
                String where = WorldPointUtil.unpackWorldX(target) + "\t" + WorldPointUtil.unpackWorldY(target) + "\t"
                    + WorldPointUtil.unpackWorldPlane(target);
                Set<Integer> starts = standable(map, target);
                if (starts.isEmpty()) {
                    w.println(where + "\tNO_WALKABLE_TILE\t\t\t\t");
                } else if (starts.stream().anyMatch(s -> has(usableReached, s))) {
                    w.println(where + "\tREACHED_BY_FLOOD\t\t\t\t");
                } else if (starts.stream().noneMatch(s -> has(allReached, s))) {
                    w.println(where + "\tNO_TRANSPORT_IN\t\t\t\t");
                } else {
                    Set<Transport> gates = gates(map, starts, into, usableReached, usableKeys);
                    if (gates.isEmpty()) {
                        w.println(where + "\tGATED_UNKNOWN\t\t\t\t");
                    }
                    for (Transport t : gates) {
                        w.println(where + "\tGATED\t" + coordinate(t.getOrigin()) + "\t" + coordinate(t.getDestination())
                            + "\t" + t.getType() + "\t" + clean(t.getObjectInfo() != null ? t.getObjectInfo() : t.getDisplayInfo()));
                    }
                }
            }
        }
    }

    /** The account's usable transports by origin; teleports under {@link Transport#UNDEFINED_ORIGIN}. */
    static Map<Integer, Set<Transport>> usableTransports(PathfinderConfig config) {
        TransportAvailability availability = config.getTransportAvailability(BankVisitState.BANKED);
        PrimitiveIntHashMap<Transport[]> packed = availability.getTransportsPacked();
        Map<Integer, Set<Transport>> usable = new HashMap<>();
        for (int origin : packed.keys()) {
            usable.computeIfAbsent(origin, o -> new LinkedHashSet<>()).addAll(List.of(packed.get(origin)));
        }
        usable.computeIfAbsent(Transport.UNDEFINED_ORIGIN, o -> new LinkedHashSet<>())
            .addAll(List.of(availability.getUsableTeleports()));
        return usable;
    }

    /** Backward from the target's tiles, over ground `usable` doesn't reach; collect the crossings. */
    static Set<Transport> gates(CollisionMap map, Set<Integer> starts, Map<Integer, List<Transport>> into,
                                BitSet usableReached, Set<String> usableKeys) {
        Set<Transport> gates = new LinkedHashSet<>();
        BitSet seen = new BitSet();
        ArrayDeque<Integer> queue = new ArrayDeque<>();
        for (int s : starts) mark(seen, queue, s);
        while (!queue.isEmpty()) {
            int p = queue.poll();
            int x = WorldPointUtil.unpackWorldX(p), y = WorldPointUtil.unpackWorldY(p), z = WorldPointUtil.unpackWorldPlane(p);
            // Walking is symmetric in the collision map, so the backward neighbours are the forward ones.
            if (map.n(x, y, z)) mark(seen, queue, WorldPointUtil.packWorldPoint(x, y + 1, z));
            if (map.s(x, y, z)) mark(seen, queue, WorldPointUtil.packWorldPoint(x, y - 1, z));
            if (map.e(x, y, z)) mark(seen, queue, WorldPointUtil.packWorldPoint(x + 1, y, z));
            if (map.w(x, y, z)) mark(seen, queue, WorldPointUtil.packWorldPoint(x - 1, y, z));
            for (Transport t : into.getOrDefault(p, List.of())) {
                int origin = t.getOrigin();
                if (origin == WorldPointUtil.UNDEFINED) {
                    if (!usableKeys.contains(key(t))) gates.add(t);  // a teleport the account can't use
                } else if (has(usableReached, origin)) {
                    if (!usableKeys.contains(key(t))) gates.add(t);  // reached ground, unusable transport
                } else {
                    mark(seen, queue, origin);
                }
            }
        }
        return gates;
    }

    /** The target if walkable, else its walkable neighbours (where a blocked target is used from). */
    static Set<Integer> standable(CollisionMap map, int target) {
        int x = WorldPointUtil.unpackWorldX(target), y = WorldPointUtil.unpackWorldY(target), z = WorldPointUtil.unpackWorldPlane(target);
        Set<Integer> tiles = new LinkedHashSet<>();
        if (!map.isBlocked(x, y, z)) {
            tiles.add(target);
            return tiles;
        }
        for (int dx = -1; dx <= 1; dx++) {
            for (int dy = -1; dy <= 1; dy++) {
                if (!map.isBlocked(x + dx, y + dy, z)) tiles.add(WorldPointUtil.packWorldPoint(x + dx, y + dy, z));
            }
        }
        return tiles;
    }

    static BitSet flood(CollisionMap map, Map<Integer, Set<Transport>> transports) {
        BitSet seen = new BitSet();
        ArrayDeque<Integer> queue = new ArrayDeque<>();
        mark(seen, queue, START);
        for (Transport t : transports.getOrDefault(Transport.UNDEFINED_ORIGIN, Set.of())) mark(seen, queue, t.getDestination());
        while (!queue.isEmpty()) {
            int p = queue.poll();
            int x = WorldPointUtil.unpackWorldX(p), y = WorldPointUtil.unpackWorldY(p), z = WorldPointUtil.unpackWorldPlane(p);
            if (map.n(x, y, z)) mark(seen, queue, WorldPointUtil.packWorldPoint(x, y + 1, z));
            if (map.s(x, y, z)) mark(seen, queue, WorldPointUtil.packWorldPoint(x, y - 1, z));
            if (map.e(x, y, z)) mark(seen, queue, WorldPointUtil.packWorldPoint(x + 1, y, z));
            if (map.w(x, y, z)) mark(seen, queue, WorldPointUtil.packWorldPoint(x - 1, y, z));
            for (Transport t : transports.getOrDefault(p, Set.of())) mark(seen, queue, t.getDestination());
        }
        return seen;
    }

    private static void mark(BitSet seen, ArrayDeque<Integer> queue, int p) {
        int i = index(p);
        if (i >= 0 && !seen.get(i)) {
            seen.set(i);
            queue.add(p);
        }
    }

    private static boolean has(BitSet set, int p) {
        int i = index(p);
        return i >= 0 && set.get(i);
    }

    private static int index(int packed) {
        if (packed == WorldPointUtil.UNDEFINED) return -1;
        int x = WorldPointUtil.unpackWorldX(packed), y = WorldPointUtil.unpackWorldY(packed);
        if (x >= MAX_X || y >= MAX_Y) return -1;
        return (WorldPointUtil.unpackWorldPlane(packed) * MAX_Y + y) * MAX_X + x;
    }

    /** Transports are reloaded per config, so match them by what they are, not identity. */
    private static String key(Transport t) {
        return t.getOrigin() + "|" + t.getDestination() + "|" + t.getType() + "|" + t.getDisplayInfo();
    }

    private static String clean(String s) {
        return s == null ? "" : s.replace('\t', ' ');
    }

    private static String coordinate(int p) {
        return p == WorldPointUtil.UNDEFINED ? "-" : WorldPointUtil.unpackWorldX(p) + " "
            + WorldPointUtil.unpackWorldY(p) + " " + WorldPointUtil.unpackWorldPlane(p);
    }
}
