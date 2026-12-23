import ghidra.app.decompiler.DecompInterface;
import ghidra.app.decompiler.DecompileResults;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.Function;
import ghidra.program.model.mem.Memory;
import ghidra.program.model.mem.MemoryBlock;
import ghidra.program.model.symbol.SourceType;
import ghidra.util.exception.CancelledException;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.PrintWriter;
import java.nio.file.Files;
import java.security.MessageDigest;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.Map;

public class ImportDqmj1Eur extends GhidraScript {
    private static final long ARM9_BASE = 0x02000000L;
    private static final long OVL_BASE = 0x02184b40L;
    private static final String NAMED_OVERLAY = "OVL1";
    private static final Image ARM9 = new Image(
        494104, "1cc98ea1f2747421ee15be1fb053d14e3bf7e5f7aa128862f60770efcf675162"
    );
    private static final Image OVERLAY1 = new Image(
        618112, "3271214f9e983fb1964b000f0c0f1557cae09e2e053359b8f966c22390abeae6"
    );
    private static final int DECOMPILE_SECONDS = 30;
    private static final String USAGE = String.join("\n",
        "usage, tested with Ghidra 12.2 on the files of dqmj1-extract unpack:",
        "analyzeHeadless <project_dir> <project_name> -import arm9.bin \\",
        "  -loader BinaryLoader -loader-baseAddr 0x02000000 -processor ARM:LE:32:v5t \\",
        "  -scriptPath ghidra -postScript ImportDqmj1Eur.java \\",
        "  <overlay_bin> <bss_size> <output_txt> [overlay_name]",
        "bss_size is the size printed by dqmj1-inspect overlays, decimal or 0x hexadecimal",
        "overlay_name is OVL1 by default, the only overlay with named functions",
        "arm9.bin and the overlay named OVL1 must be those of the European ROM"
    );

    private record Image(long size, String sha256) {
        void requireSize(String file, long found) {
            if (found != size) {
                throw new IllegalArgumentException(
                    file + " holds " + found + " bytes, that of the European ROM " + size
                );
            }
        }

        void requireContent(String file, byte[] content) throws Exception {
            requireSize(file, content.length);
            byte[] digest = MessageDigest.getInstance("SHA-256").digest(content);
            String found = HexFormat.of().formatHex(digest);
            if (!found.equals(sha256)) {
                throw new IllegalArgumentException(
                    file + " has the SHA-256 " + found + ", that of the European ROM " + sha256
                );
            }
        }
    }

    private record Arguments(File overlay, long bssSize, String output, String name) {}

    private static final class ImportFailure extends Error {
        ImportFailure(Exception cause) {
            super("ImportDqmj1Eur failed: " + cause.getMessage(), cause);
        }
    }

    @Override
    protected void run() throws Exception {
        try {
            Arguments arguments = parseArguments(getScriptArgs());
            requireProgram();
            requireOverlay(arguments);
            createBlocks(arguments);
            Map<Long, String> symbols = buildSymbolMap(arguments.name());
            nameFunctions(symbols);
            decompile(symbols, arguments.output());
        } catch (CancelledException cancelled) {
            throw cancelled;
        } catch (Exception cause) {
            throw new ImportFailure(cause);
        }
    }

    private static Arguments parseArguments(String[] args) {
        if (args.length < 3 || args.length > 4) {
            throw new IllegalArgumentException(args.length + " arguments\n" + USAGE);
        }
        File overlay = new File(args[0]);
        if (!overlay.isFile() || overlay.length() == 0) {
            throw new IllegalArgumentException(overlay + " is absent or empty\n" + USAGE);
        }
        long bssSize;
        try {
            bssSize = Long.decode(args[1]);
        } catch (NumberFormatException cause) {
            throw new IllegalArgumentException(args[1] + " is not a size\n" + USAGE, cause);
        }
        if (bssSize < 0) {
            throw new IllegalArgumentException(args[1] + " is not a size\n" + USAGE);
        }
        return new Arguments(overlay, bssSize, args[2], args.length == 4 ? args[3] : NAMED_OVERLAY);
    }

    private void requireProgram() throws Exception {
        MemoryBlock program = currentProgram.getMemory().getBlock(toAddr(ARM9_BASE));
        if (program == null || program.getStart().getOffset() != ARM9_BASE) {
            throw new IllegalArgumentException("arm9.bin is not loaded at 0x02000000\n" + USAGE);
        }
        ARM9.requireSize("arm9.bin", program.getSize());
        byte[] content = new byte[Math.toIntExact(program.getSize())];
        program.getBytes(program.getStart(), content);
        ARM9.requireContent("arm9.bin", content);
    }

    private static void requireOverlay(Arguments arguments) throws Exception {
        if (arguments.name().equals(NAMED_OVERLAY)) {
            File overlay = arguments.overlay();
            OVERLAY1.requireSize(overlay.toString(), overlay.length());
            OVERLAY1.requireContent(overlay.toString(), Files.readAllBytes(overlay.toPath()));
        }
    }

    private void createBlocks(Arguments arguments) throws Exception {
        Memory memory = currentProgram.getMemory();
        Address start = toAddr(OVL_BASE);
        long size = arguments.overlay().length();
        try (FileInputStream content = new FileInputStream(arguments.overlay())) {
            MemoryBlock block = memory.createInitializedBlock(
                arguments.name(), start, content, size, monitor, false
            );
            block.setPermissions(true, true, true);
        }
        if (arguments.bssSize() > 0) {
            MemoryBlock bss = memory.createUninitializedBlock(
                arguments.name() + "_BSS", start.add(size), arguments.bssSize(), false
            );
            bss.setPermissions(true, true, false);
        }
    }

    private void nameFunctions(Map<Long, String> symbols) throws Exception {
        for (Map.Entry<Long, String> entry : symbols.entrySet()) {
            Address address = toAddr(entry.getKey());
            disassemble(address);
            Function function = getFunctionAt(address);
            if (function != null) {
                function.setName(entry.getValue(), SourceType.USER_DEFINED);
            } else if (createFunction(address, entry.getValue()) == null) {
                throw new IllegalStateException("no function at " + address);
            }
        }
    }

    private void decompile(Map<Long, String> symbols, String output) throws Exception {
        DecompInterface decompiler = new DecompInterface();
        try (PrintWriter writer = new PrintWriter(output, "UTF-8")) {
            if (!decompiler.openProgram(currentProgram)) {
                throw new IllegalStateException(decompiler.getLastMessage());
            }
            for (Map.Entry<Long, String> entry : symbols.entrySet()) {
                Function function = getFunctionAt(toAddr(entry.getKey()));
                DecompileResults results =
                    decompiler.decompileFunction(function, DECOMPILE_SECONDS, monitor);
                if (!results.decompileCompleted()) {
                    throw new IllegalStateException(
                        entry.getValue() + " is not decompiled: " + results.getErrorMessage()
                    );
                }
                writer.printf("=== 0x%08x %s ===%n", entry.getKey(), entry.getValue());
                writer.println(results.getDecompiledFunction().getC());
            }
            if (writer.checkError()) {
                throw new IOException(output + " cannot be written");
            }
        } finally {
            decompiler.dispose();
        }
    }

    private static Map<Long, String> buildSymbolMap(String ovlName) {
        Map<Long, String> map = new LinkedHashMap<>();
        map.put(0x0201d22cL, "ansi_rand");
        map.put(0x0201d260L, "ansi_srand");
        map.put(0x02035830L, "battle_prng_next");
        map.put(0x0203e634L, "game_prng_seed");
        map.put(0x0203e650L, "game_prng_next");
        map.put(0x0205aa4cL, "exp_total_at_level");
        map.put(0x0205aa9cL, "ability_curve_lookup");
        map.put(0x0205aab8L, "skill_point_lookup");
        map.put(0x0205b6a0L, "save_init");
        map.put(0x0205b6ccL, "save_slot_checksum");
        map.put(0x0205b6f8L, "save_slot_pack");
        map.put(0x0205bb04L, "save_slot_validate");
        if (NAMED_OVERLAY.equals(ovlName)) {
            map.put(0x0218699cL, "battle_load_damage_tables");
            map.put(0x02187328L, "battle_physical_base_damage");
            map.put(0x021874b8L, "battle_spell_base_damage");
            map.put(0x02188b9cL, "battle_dispatch_action_formula");
            map.put(0x02189090L, "battle_dispatch_item_formula");
            map.put(0x021890e4L, "battle_normal_attack");
            map.put(0x02189218L, "battle_critical_damage");
            map.put(0x0219638cL, "battle_apply_hp_delta");
            map.put(0x021a6bc0L, "battle_tier_chance_succeeds");
            map.put(0x021a79c0L, "battle_status_succeeds");
            map.put(0x021a7c8cL, "battle_resistance_rate");
            map.put(0x02204474L, "battle_load_ai_tables");
        }
        return map;
    }
}
