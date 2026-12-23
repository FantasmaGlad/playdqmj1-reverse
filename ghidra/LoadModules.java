import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.mem.Memory;
import ghidra.program.model.mem.MemoryBlock;
import java.io.File;
import java.io.FileInputStream;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.List;

public class LoadModules extends GhidraScript {
    private static final String FINDER = "ARM Aggressive Instruction Finder";
    private static final String USAGE = String.join("\n",
        "usage, tested with Ghidra 12.2 on the directory written by dqmj1-map images:",
        "analyzeHeadless <project_dir> <project_name> -import <images>/arm9.bin \\",
        "  -loader BinaryLoader -loader-baseAddr 0x02000000 -processor ARM:LE:32:v5t \\",
        "  -scriptPath ghidra -preScript LoadModules.java <images> arm9 <module>... \\",
        "  -postScript ExportFunctions.java <output_txt>",
        "The first module is the imported file, the others are loaded beside it."
    );

    private record Module(String name, long address, long size, long zeroed) {}

    @Override
    protected void run() throws Exception {
        String[] arguments = getScriptArgs();
        if (arguments.length < 2) {
            throw new IllegalArgumentException(arguments.length + " arguments\n" + USAGE);
        }
        File images = new File(arguments[0]);
        List<String> layout = Files.readAllLines(new File(images, "layout.txt").toPath());
        for (int index = 1; index < arguments.length; index++) {
            load(images, find(layout, arguments[index]), index == 1);
        }
        setAnalysisOption(currentProgram, FINDER, "true");
        for (String line : layout) {
            String[] words = line.split(" ");
            if (words[0].equals("entry") && List.of(arguments).contains(words[1])) {
                Address entry = toAddr(Long.decode(words[2]));
                addEntryPoint(entry);
                disassemble(entry);
                createFunction(entry, null);
            }
        }
    }

    private static Module find(List<String> layout, String name) {
        List<Module> found = new ArrayList<>();
        for (String line : layout) {
            String[] words = line.split(" ");
            if (words[0].equals("module") && words[1].equals(name)) {
                found.add(new Module(
                    name, Long.decode(words[2]), Long.decode(words[3]), Long.decode(words[4])
                ));
            }
        }
        if (found.size() != 1) {
            throw new IllegalArgumentException(name + " is not in layout.txt\n" + USAGE);
        }
        return found.get(0);
    }

    private void load(File images, Module module, boolean imported) throws Exception {
        Memory memory = currentProgram.getMemory();
        Address start = toAddr(module.address());
        MemoryBlock block = memory.getBlock(start);
        if (!imported) {
            try (FileInputStream content =
                    new FileInputStream(new File(images, module.name() + ".bin"))) {
                block = memory.createInitializedBlock(
                    module.name(), start, content, module.size(), monitor, false
                );
            }
        }
        if (block == null || block.getSize() != module.size()) {
            throw new IllegalStateException(module.name() + " is not loaded at " + start);
        }
        block.setName(module.name());
        block.setPermissions(true, true, true);
        if (module.zeroed() > 0) {
            memory.createUninitializedBlock(
                module.name() + ".zeroed", start.add(module.size()), module.zeroed(), false
            ).setPermissions(true, true, false);
        }
    }
}
