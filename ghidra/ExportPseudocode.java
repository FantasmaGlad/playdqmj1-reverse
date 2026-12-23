import com.google.gson.JsonArray;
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
import java.util.regex.Matcher;
import java.util.regex.Pattern;

public class ExportPseudocode extends GhidraScript {
    private static final int DECOMPILE_SECONDS = 60;
    private static final String HEADER = "#pragma pseudocode raw\n\n";
    private static final Pattern CHARACTER = Pattern.compile("'(\\\\x[0-9a-f]{2}|\\\\?.)'");
    private static final Pattern TEXT = Pattern.compile("[\"'\\\\]|/\\*|//");
    private static final String USAGE = String.join("\n",
        "usage: -postScript ExportPseudocode.java <map> <out_dir> <module>...,",
        "after LoadModules.java",
        "Writes <out_dir>/<module>/<address>.c for each function of these modules",
        "that the notes of the map call game, with its functions and no others."
    );

    private record Entry(Address address, long size, boolean thumb, boolean game) {}

    @Override
    protected void run() throws Exception {
        String[] arguments = getScriptArgs();
        if (arguments.length < 3) {
            throw new IllegalArgumentException(arguments.length + " arguments\n" + USAGE);
        }
        Path map = Path.of(arguments[0]);
        Map<Address, Entry> entries = new TreeMap<>();
        for (MemoryBlock block : currentProgram.getMemory().getBlocks()) {
            Path folder = map.resolve(block.getName());
            if (block.isInitialized() && Files.exists(folder.resolve("facts.json"))) {
                read(folder, entries);
            }
        }
        align(entries);
        analyzeChanges(currentProgram);
        align(entries);
        for (Entry entry : entries.values()) {
            fixLiterals(entry);
        }
        hideTexts();
        List<String> modules = List.of(arguments).subList(2, arguments.length);
        List<Entry> chosen = new ArrayList<>();
        for (Entry entry : entries.values()) {
            if (entry.game() && modules.contains(blockOf(entry.address()))) {
                chosen.add(entry);
            }
        }
        export(chosen, Path.of(arguments[1]));
    }

    private String blockOf(Address address) {
        return currentProgram.getMemory().getBlock(address).getName();
    }

    private static JsonArray list(Path file, String name) throws IOException {
        JsonObject content = JsonParser.parseString(Files.readString(file)).getAsJsonObject();
        return content.getAsJsonArray(name);
    }

    private void read(Path folder, Map<Address, Entry> entries) throws IOException {
        TreeSet<String> game = new TreeSet<>();
        Path notes = folder.resolve("notes.json");
        if (Files.exists(notes)) {
            for (JsonElement element : list(notes, "entries")) {
                JsonObject note = element.getAsJsonObject();
                String origin = note.getAsJsonObject("origin").get("value").getAsString();
                if (note.get("kind").getAsString().equals("function") && origin.equals("game")) {
                    game.add(note.get("address").getAsString());
                }
            }
        }
        for (JsonElement element : list(folder.resolve("facts.json"), "functions")) {
            JsonObject facts = element.getAsJsonObject();
            String text = facts.get("address").getAsString();
            boolean thumb = facts.get("mode").getAsString().equals("thumb");
            Address address = toAddr(Long.decode(text));
            long size = facts.get("size").getAsLong();
            entries.put(address, new Entry(address, size, thumb, game.contains(text)));
        }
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

    private void export(List<Entry> chosen, Path out) throws Exception {
        DecompInterface decompiler = open();
        int written = 0;
        try {
            for (Entry entry : chosen) {
                monitor.checkCancelled();
                Address address = entry.address();
                DecompileResults results = decompiler.decompileFunction(
                    getFunctionAt(address), DECOMPILE_SECONDS, monitor);
                String reason = results.getErrorMessage().strip().replace('\n', ' ');
                if (results.decompileCompleted()) {
                    String text = numbered(results.getDecompiledFunction().getC());
                    Matcher left = TEXT.matcher(text);
                    if (!left.find()) {
                        Path file = out.resolve(blockOf(address)).resolve("0x" + address + ".c");
                        Files.createDirectories(file.getParent());
                        Files.writeString(file, HEADER + text.strip() + "\n");
                        written++;
                        continue;
                    }
                    reason = "a text or a comment remains";
                }
                println("not exported: " + blockOf(address) + " " + address + ": " + reason);
            }
        } finally {
            decompiler.dispose();
        }
        println("exported " + written + " of " + chosen.size() + " functions");
    }

    private static String numbered(String text) {
        return CHARACTER.matcher(text).replaceAll(found -> {
            String character = found.group(1);
            if (character.startsWith("\\x")) {
                return "0x" + character.substring(2);
            }
            int last = character.charAt(character.length() - 1);
            if (character.length() > 1) {
                last = switch (last) {
                    case '0' -> 0;
                    case 'a' -> 7;
                    case 'b' -> 8;
                    case 't' -> 9;
                    case 'n' -> 10;
                    case 'v' -> 11;
                    case 'f' -> 12;
                    case 'r' -> 13;
                    default -> last;
                };
            }
            return String.format("0x%02x", last);
        });
    }
}
