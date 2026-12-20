import ghidra.app.decompiler.DecompInterface;
import ghidra.app.decompiler.DecompileResults;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.Function;
import ghidra.program.model.listing.FunctionManager;
import ghidra.program.model.mem.Memory;
import ghidra.program.model.mem.MemoryBlock;
import ghidra.program.model.symbol.SourceType;
import java.io.File;
import java.io.FileInputStream;
import java.io.PrintWriter;
import java.util.LinkedHashMap;
import java.util.Map;

public class ImportDqmj1Eur extends GhidraScript {
    private static final long OVL_BASE = 0x02184b40L;

    @Override
    protected void run() throws Exception {
        String[] args = getScriptArgs();
        if (args.length < 2) {
            printerr("usage: ImportDqmj1Eur.java <overlay_bin> <output_txt> [overlay_name]");
            return;
        }
        File ovlFile = new File(args[0]);
        String outPath = args[1];
        String ovlName = args.length >= 3 ? args[2] : "OVL1";

        Memory mem = currentProgram.getMemory();
        Address ovlAddr = toAddr(OVL_BASE);
        try (FileInputStream fis = new FileInputStream(ovlFile)) {
            MemoryBlock block = mem.createInitializedBlock(
                ovlName, ovlAddr, fis, ovlFile.length(), monitor, false
            );
            block.setRead(true);
            block.setWrite(true);
            block.setExecute(true);
        }

        Map<Long, String> symbols = buildSymbolMap(ovlName);
        FunctionManager fm = currentProgram.getFunctionManager();
        for (Map.Entry<Long, String> entry : symbols.entrySet()) {
            Address addr = toAddr(entry.getKey());
            disassemble(addr);
            Function fn = fm.getFunctionAt(addr);
            if (fn == null) {
                createFunction(addr, entry.getValue());
            } else {
                fn.setName(entry.getValue(), SourceType.USER_DEFINED);
            }
        }

        DecompInterface decomp = new DecompInterface();
        decomp.openProgram(currentProgram);
        try (PrintWriter pw = new PrintWriter(outPath, "UTF-8")) {
            for (Map.Entry<Long, String> entry : symbols.entrySet()) {
                Function fn = fm.getFunctionAt(toAddr(entry.getKey()));
                pw.printf("=== 0x%08x %s ===%n", entry.getKey(), entry.getValue());
                if (fn == null) {
                    pw.println("NO_FUNCTION");
                    continue;
                }
                DecompileResults res = decomp.decompileFunction(fn, 30, monitor);
                if (res.decompileCompleted()) {
                    pw.println(res.getDecompiledFunction().getC());
                } else {
                    pw.println("DECOMPILE_FAILED: " + res.getErrorMessage());
                }
            }
        } finally {
            decomp.dispose();
        }
    }

    private static Map<Long, String> buildSymbolMap(String ovlName) {
        Map<Long, String> map = new LinkedHashMap<>();
        map.put(0x0201d22cL, "ansi_rand");
        map.put(0x0201d260L, "ansi_srand");
        map.put(0x02035830L, "battle_prng_next");
        map.put(0x0203e634L, "game_prng_seed");
        map.put(0x0203e650L, "game_prng_next");
        map.put(0x0205aa60L, "exp_curve_lookup");
        map.put(0x0205aa9cL, "ability_curve_lookup");
        map.put(0x0205aab8L, "skill_point_lookup");
        map.put(0x0205b6a0L, "save_init");
        map.put(0x0205b6ccL, "save_slot_checksum");
        map.put(0x0205b6f8L, "save_slot_pack");
        map.put(0x0205bb04L, "save_slot_validate");
        if ("OVL1".equals(ovlName)) {
            map.put(0x0218699cL, "battle_load_damage_tables");
            map.put(0x02187328L, "battle_physical_base_damage");
            map.put(0x021874b8L, "battle_spell_base_damage");
            map.put(0x02189090L, "battle_dispatch_formula");
            map.put(0x021890e4L, "battle_normal_attack");
            map.put(0x02189218L, "battle_critical_damage");
            map.put(0x0219638cL, "battle_apply_hp_delta");
            map.put(0x021a6bc0L, "battle_resistance_tier0");
            map.put(0x021a79c0L, "battle_resistance_dispatch");
            map.put(0x021a7c8cL, "battle_post_damage_modifiers");
            map.put(0x02204474L, "battle_load_ai_tables");
        }
        return map;
    }
}
