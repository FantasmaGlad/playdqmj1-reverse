import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import ghidra.app.cmd.disassemble.ArmDisassembleCommand;
import ghidra.app.cmd.function.CreateFunctionCmd;
import ghidra.app.decompiler.DecompInterface;
import ghidra.app.decompiler.DecompileOptions;
import ghidra.app.decompiler.DecompileResults;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.address.AddressSet;
import ghidra.program.model.data.MutabilitySettingsDefinition;
import ghidra.program.model.listing.Data;
import ghidra.program.model.listing.Function;
import ghidra.program.model.listing.FunctionManager;
import ghidra.program.model.listing.Instruction;
import ghidra.program.model.mem.MemoryBlock;
import ghidra.program.model.symbol.Reference;
import ghidra.program.model.symbol.SourceType;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.TreeSet;

public class ExportPseudocode extends GhidraScript {
    private static final int DECOMPILE_SECONDS = 60;
    private static final String USAGE = String.join("\n",
        "usage: -postScript ExportPseudocode.java <map> <raw_dir> <module>...,",
        "after LoadModules.java",
        "Writes <raw_dir>/<module>.txt, with every function of the module in the map,",
        "for dqmj1-map pseudocode. analyzeHeadless fails when this script does."
    );

    private record Entry(Address address, long size, boolean thumb) {}

    private static final class Failure extends Error {
        Failure(Exception cause) {
            super(cause.toString(), cause);
        }
    }

    @Override
    protected void run() {
        try {
            export(getScriptArgs());
        } catch (Exception cause) {
            throw new Failure(cause);
        }
    }

    private void export(String[] arguments) throws Exception {
        if (arguments.length < 3) {
            throw new IllegalArgumentException(arguments.length + " arguments\n" + USAGE);
        }
        Path map = Path.of(arguments[0]);
        Path out = Path.of(arguments[1]);
        List<String> modules = List.of(arguments).subList(2, arguments.length);
        for (String module : modules) {
            Files.deleteIfExists(out.resolve(module + ".txt"));
        }
        Map<String, List<Entry>> loaded = new TreeMap<>();
        Map<Address, Entry> entries = new TreeMap<>();
        for (MemoryBlock block : currentProgram.getMemory().getBlocks()) {
            Path facts = map.resolve(block.getName()).resolve("facts.json");
            if (block.isInitialized() && Files.exists(facts)) {
                List<Entry> functions = read(facts);
                loaded.put(block.getName(), functions);
                functions.forEach(entry -> entries.put(entry.address(), entry));
            }
        }
        for (String module : modules) {
            if (!loaded.containsKey(module)) {
                throw new IllegalArgumentException(
                    module + " is not loaded, or " + map + " does not describe it\n" + USAGE);
            }
        }
        align(entries);
        analyzeChanges(currentProgram);
        align(entries);
        for (Entry entry : entries.values()) {
            fixLiterals(entry);
        }
        hideTexts();
        Files.createDirectories(out);
        for (String module : modules) {
            String text = decompile(module, loaded.get(module));
            Files.writeString(out.resolve(module + ".txt"), text);
        }
    }

    private List<Entry> read(Path facts) throws IOException {
        JsonObject content = JsonParser.parseString(Files.readString(facts)).getAsJsonObject();
        List<Entry> entries = new ArrayList<>();
        for (JsonElement element : content.getAsJsonArray("functions")) {
            JsonObject function = element.getAsJsonObject();
            boolean thumb = function.get("mode").getAsString().equals("thumb");
            Address address = toAddr(Long.decode(function.get("address").getAsString()));
            entries.add(new Entry(address, function.get("size").getAsLong(), thumb));
        }
        return entries;
    }

    private void align(Map<Address, Entry> entries) throws Exception {
        FunctionManager functions = currentProgram.getFunctionManager();
        TreeSet<Address> extra = new TreeSet<>();
        for (Function function : functions.getFunctions(true)) {
            if (!entries.containsKey(function.getEntryPoint())) {
                extra.add(function.getEntryPoint());
            }
        }
        for (Address address : extra) {
            functions.removeFunction(address);
        }
        for (Entry entry : entries.values()) {
            Address address = entry.address();
            if (getInstructionAt(address) == null) {
                clearListing(address);
                AddressSet start = new AddressSet(address);
                new ArmDisassembleCommand(start, null, entry.thumb())
                    .applyTo(currentProgram, monitor);
            }
            boolean known = functions.getFunctionAt(address) != null;
            CreateFunctionCmd command = new CreateFunctionCmd(
                null, address, null, SourceType.ANALYSIS, false, known);
            if (!command.applyTo(currentProgram, monitor)) {
                throw new IllegalStateException(address + ": " + command.getStatusMsg());
            }
            Function function = functions.getFunctionAt(address);
            if (function.isThunk()) {
                function.setThunkedFunction(null);
            }
        }
    }

    private void fixLiterals(Entry entry) throws Exception {
        AddressSet body = new AddressSet(entry.address(), entry.address().add(entry.size() - 1));
        for (Instruction instruction : currentProgram.getListing().getInstructions(body, true)) {
            for (Reference reference : instruction.getReferencesFrom()) {
                Address literal = reference.getToAddress();
                if (!reference.getReferenceType().isRead() || !body.contains(literal)) {
                    continue;
                }
                Data data = getDataAt(literal);
                if (data == null) {
                    data = getUndefinedDataAt(literal);
                }
                if (data != null) {
                    MutabilitySettingsDefinition.DEF.setChoice(
                        data, MutabilitySettingsDefinition.CONSTANT);
                }
            }
        }
    }

    private void hideTexts() throws Exception {
        List<Data> texts = new ArrayList<>();
        List<Data> pointers = new ArrayList<>();
        for (Data data : currentProgram.getListing().getDefinedData(true)) {
            if (data.hasStringValue()) {
                texts.add(data);
            } else if (data.isPointer()) {
                pointers.add(data);
            }
        }
        for (Data text : texts) {
            Address address = text.getAddress();
            clearListing(address, text.getMaxAddress());
            createLabel(address, "s_" + address, true, SourceType.USER_DEFINED);
        }
        TreeSet<Address> hidden = new TreeSet<>();
        texts.forEach(text -> hidden.add(text.getMinAddress()));
        for (Data pointer : pointers) {
            if (pointer.getValue() instanceof Address target && hidden.contains(target)) {
                Address address = pointer.getAddress();
                createLabel(address, "PTR_s_" + address, true, SourceType.USER_DEFINED);
            }
        }
    }

    private DecompInterface open() {
        DecompileOptions options = new DecompileOptions();
        options.grabFromProgram(currentProgram);
        options.setCommentStyle(DecompileOptions.CommentStyleEnum.CStyle);
        options.setHeadCommentIncluded(false);
        options.setPLATECommentIncluded(false);
        options.setPRECommentIncluded(false);
        options.setPOSTCommentIncluded(false);
        options.setEOLCommentIncluded(false);
        options.setWARNCommentIncluded(false);
        options.setMaxWidth(80);
        DecompInterface decompiler = new DecompInterface();
        decompiler.setOptions(options);
        if (!decompiler.openProgram(currentProgram)) {
            throw new IllegalStateException(decompiler.getLastMessage());
        }
        return decompiler;
    }

    private String decompile(String module, List<Entry> functions) throws Exception {
        StringBuilder text = new StringBuilder("@ module " + module + "\n");
        DecompInterface decompiler = open();
        try {
            for (Entry entry : functions) {
                monitor.checkCancelled();
                DecompileResults results = decompiler.decompileFunction(
                    getFunctionAt(entry.address()), DECOMPILE_SECONDS, monitor);
                text.append("@ function 0x").append(entry.address()).append('\n');
                if (results.decompileCompleted()) {
                    text.append(results.getDecompiledFunction().getC().strip()).append('\n');
                } else {
                    String reason = results.getErrorMessage().strip().replace('\n', ' ');
                    text.append("@ failed ").append(reason).append('\n');
                }
            }
        } finally {
            decompiler.dispose();
        }
        println("decompiled " + functions.size() + " functions of " + module);
        return text.append("@ end\n").toString();
    }
}
