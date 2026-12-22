import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.address.AddressSetView;
import ghidra.program.model.lang.Register;
import ghidra.program.model.listing.Function;
import ghidra.program.model.mem.MemoryBlock;
import java.io.IOException;
import java.io.PrintWriter;
import java.math.BigInteger;

public class ExportFunctions extends GhidraScript {
    private static final String USAGE =
        "usage: -postScript ExportFunctions.java <output_txt>, after LoadModules.java";

    @Override
    protected void run() throws Exception {
        String[] arguments = getScriptArgs();
        if (arguments.length != 1) {
            throw new IllegalArgumentException(arguments.length + " arguments\n" + USAGE);
        }
        Register thumb = currentProgram.getRegister("TMode");
        if (thumb == null) {
            throw new IllegalStateException("the processor has no Thumb mode");
        }
        try (PrintWriter writer = new PrintWriter(arguments[0], "UTF-8")) {
            for (Function function : currentProgram.getFunctionManager().getFunctions(true)) {
                Address entry = function.getEntryPoint();
                MemoryBlock block = currentProgram.getMemory().getBlock(entry);
                if (block == null || !block.isInitialized()) {
                    continue;
                }
                AddressSetView body = function.getBody();
                long size = body.getMaxAddress().subtract(entry) + 1;
                BigInteger mode =
                    currentProgram.getProgramContext().getValue(thumb, entry, false);
                boolean isThumb = mode != null && mode.signum() != 0;
                writer.printf("%s 0x%08x %d %s%n",
                    block.getName(), entry.getOffset(), size, isThumb ? "thumb" : "arm");
            }
            if (writer.checkError()) {
                throw new IOException(arguments[0] + " cannot be written");
            }
        }
    }
}
