package plugintargets;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.PrintWriter;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.BitSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import shortestpath.WorldPointUtil;
import shortestpath.pathfinder.CollisionMap;
import shortestpath.pathfinder.SplitFlagMap;
import shortestpath.transport.ResourceLoader;
import shortestpath.transport.Transport;

/**
 * Which tiles in some boxes are walkable, and which of those a player could ever reach from
 * Lumbridge: walking plus every transport in the plugin's data, ignoring requirements (so teleports
 * reach their landings from anywhere). Sailing between moorings is not included.
 *
 * <p>Input: TSV {@code name x0 y0 x1 y1 z} (half-open boxes). Output: per box, a line
 * {@code box name x0 y0 x1 y1 z} then one row string per y (north first) of {@code #} blocked,
 * {@code .} walkable but unreached, {@code R} reached; then {@code transport ox oy oz dx dy dz type}
 * for every transport with an end in the box.
 */
public final class ReachMask {
    private ReachMask() { }

    public static void main(String[] args) throws IOException {
        Path in = Paths.get(args[0]);
        Path out = Paths.get(args[1]);
        CollisionMap map = new CollisionMap(SplitFlagMap.fromResources());
        Map<Integer, Set<Transport>> transports = ResourceLoader.transports();
        BitSet reached = flood(map, transports, WorldPointUtil.packWorldPoint(3222, 3218, 0));
        System.err.println("reached " + reached.cardinality() + " tiles");

        List<String[]> boxes = new ArrayList<>();
        try (BufferedReader reader = Files.newBufferedReader(in, StandardCharsets.UTF_8)) {
            String line;
            while ((line = reader.readLine()) != null) {
                if (!line.isBlank() && !line.startsWith("name\t")) boxes.add(line.split("\t"));
            }
        }
        try (PrintWriter w = new PrintWriter(Files.newBufferedWriter(out, StandardCharsets.UTF_8))) {
            for (String[] b : boxes) {
                int x0 = Integer.parseInt(b[1]), y0 = Integer.parseInt(b[2]);
                int x1 = Integer.parseInt(b[3]), y1 = Integer.parseInt(b[4]), z = Integer.parseInt(b[5]);
                w.println("box\t" + String.join("\t", b));
                for (int y = y1 - 1; y >= y0; y--) {
                    StringBuilder row = new StringBuilder(x1 - x0);
                    for (int x = x0; x < x1; x++) {
                        int p = WorldPointUtil.packWorldPoint(x, y, z);
                        int i = index(p);
                        row.append(map.isBlocked(x, y, z) ? '#' : i >= 0 && reached.get(i) ? 'R' : '.');
                    }
                    w.println(row);
                }
                for (Set<Transport> set : transports.values()) {
                    for (Transport t : set) {
                        if (inBox(t.getOrigin(), x0, y0, x1, y1, z) || inBox(t.getDestination(), x0, y0, x1, y1, z)) {
                            w.println("transport\t" + coordinate(t.getOrigin()) + "\t" + coordinate(t.getDestination())
                                + "\t" + t.getType());
                        }
                    }
                }
            }
        }
    }

    /** Breadth-first over cardinal walking moves and transports, from start and every teleport landing. */
    static BitSet flood(CollisionMap map, Map<Integer, Set<Transport>> transports, int start) {
        BitSet seen = new BitSet();
        ArrayDeque<Integer> queue = new ArrayDeque<>();
        visit(seen, queue, start);
        Set<Transport> teleports = transports.get(Transport.UNDEFINED_ORIGIN);
        if (teleports != null) {
            for (Transport t : teleports) visit(seen, queue, t.getDestination());
        }
        while (!queue.isEmpty()) {
            int p = queue.poll();
            int x = WorldPointUtil.unpackWorldX(p), y = WorldPointUtil.unpackWorldY(p), z = WorldPointUtil.unpackWorldPlane(p);
            if (map.n(x, y, z)) visit(seen, queue, WorldPointUtil.packWorldPoint(x, y + 1, z));
            if (map.s(x, y, z)) visit(seen, queue, WorldPointUtil.packWorldPoint(x, y - 1, z));
            if (map.e(x, y, z)) visit(seen, queue, WorldPointUtil.packWorldPoint(x + 1, y, z));
            if (map.w(x, y, z)) visit(seen, queue, WorldPointUtil.packWorldPoint(x - 1, y, z));
            Set<Transport> from = transports.get(p);
            if (from != null) {
                for (Transport t : from) visit(seen, queue, t.getDestination());
            }
        }
        return seen;
    }

    private static void visit(BitSet seen, ArrayDeque<Integer> queue, int p) {
        if (p == WorldPointUtil.UNDEFINED) return;
        int i = index(p);
        if (i >= 0 && !seen.get(i)) {
            seen.set(i);
            queue.add(p);
        }
    }

    private static final int MAX_X = 8192, MAX_Y = 16384;

    /** A dense non-negative index for a tile (packed points on planes 2-3 are negative); -1 off the map. */
    private static int index(int packed) {
        int x = WorldPointUtil.unpackWorldX(packed), y = WorldPointUtil.unpackWorldY(packed);
        int z = WorldPointUtil.unpackWorldPlane(packed);
        if (x >= MAX_X || y >= MAX_Y) return -1;
        return (z * MAX_Y + y) * MAX_X + x;
    }

    private static boolean inBox(int p, int x0, int y0, int x1, int y1, int z) {
        if (p == WorldPointUtil.UNDEFINED) return false;
        int x = WorldPointUtil.unpackWorldX(p), y = WorldPointUtil.unpackWorldY(p);
        return WorldPointUtil.unpackWorldPlane(p) == z && x >= x0 && x < x1 && y >= y0 && y < y1;
    }

    private static String coordinate(int p) {
        return p == WorldPointUtil.UNDEFINED ? "-" : WorldPointUtil.unpackWorldX(p) + " "
            + WorldPointUtil.unpackWorldY(p) + " " + WorldPointUtil.unpackWorldPlane(p);
    }
}
