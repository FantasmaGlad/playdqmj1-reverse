import struct
from dataclasses import replace

from player.cartridge import identify
from player.entry import way
from player.function import Function
from tests import fabric
from tests.fabric import COUNT
from tests.test_documents import Bench

AT, FAR, STUB = 0x02000200, 0x02000800, 0x01FF8000
THUMB = struct.pack("<2H", 0x4778, 0x46C0)


def load(target):
    return struct.pack("<2I", 0xE51FF004, target)


class EntryTest(Bench):
    def way(self, entry, pieces, counter=None, placed=FAR):
        original = identify(self.bench.rom, fabric.digest(fabric.rom()))
        images = {name: bytearray(image) for name, image in original.images.items()}
        for address, code in pieces:
            module = "arm9" if address >= fabric.MAIN else "arm9-itcm"
            at = address - original.base_of(module)
            images[module][at:at + len(code)] = code
        built = replace(original, images={name: bytes(image) for name, image in images.items()})
        function = Function("arm9", AT, "x", placed, entry, counter, True)
        return way(built, function, entry)

    def leads(self, *told):
        return self.way(*told) is not None

    def test_every_way_of_the_linker_leads_to_the_code(self):
        counter = STUB + 32
        near, far = COUNT + fabric.jump(STUB + 24, FAR), COUNT + load(FAR)
        for entry, pieces, counted in (
            (FAR, (), None), (FAR | 1, (), None), (AT, [(AT, fabric.jump(AT, FAR))], None),
            (AT, [(AT, load(FAR))], None), (STUB, [(STUB, near)], counter),
            (STUB, [(STUB, far)], counter), (STUB, [(STUB, COUNT + load(FAR | 1))], counter),
            (AT, [(AT, fabric.jump(AT, STUB)), (STUB, near)], counter),
            (AT | 1, [(AT, THUMB + fabric.jump(AT + 4, FAR))], None),
            (AT + 2 | 1, [(AT + 2, b"\xc0\x46" + THUMB + load(FAR))], None),
        ):
            self.assertTrue(self.leads(entry, pieces, counted), (hex(entry), pieces))

    def test_a_way_tells_each_word_that_it_goes_through(self):
        relay = COUNT + load(FAR)
        pieces = [(AT, THUMB + load(STUB)), (STUB, relay)]
        found = self.way(AT | 1, pieces, STUB + 32)
        self.assertEqual(found, {*range(AT, AT + 12, 4), *range(STUB, STUB + 32, 4)})
        self.assertEqual(self.way(FAR, ()), set())
        after_two = [(AT + 2, b"\xc0\x46" + THUMB + fabric.jump(AT + 8, FAR))]
        self.assertEqual(self.way(AT + 2 | 1, after_two), {AT + 4, AT + 8})

    def test_a_way_has_four_jumps_at_most(self):
        for count, admitted in ((4, True), (5, False)):
            places = [*range(AT, AT + 4 * count, 4), FAR]
            pieces = [(one, fabric.jump(one, other)) for one, other in zip(places, places[1:])]
            self.assertEqual(self.leads(AT, pieces), admitted)

    def test_a_counter_out_of_the_relay_of_the_entry_is_refused(self):
        relay = COUNT + fabric.jump(STUB + 24, FAR)
        for entry, code, counter in (
            (FAR, relay, STUB + 32), (AT, relay, STUB + 32), (STUB, relay, STUB + 28),
            (STUB, relay, STUB + 36), (STUB, fabric.jump(STUB, FAR), STUB + 32),
            (STUB, relay[:4] + b"\x18" + relay[5:], STUB + 32),
            (STUB, bytes(4) + relay[4:], STUB + 32),
        ):
            pieces = [(AT, fabric.jump(AT, FAR)), (STUB, code)]
            self.assertFalse(self.leads(entry, pieces, counter), (hex(entry), hex(counter)))

    def test_an_entry_that_leads_elsewhere_is_refused(self):
        there, stub = FAR + 4, COUNT + fabric.jump(STUB + 24, FAR + 4)
        for entry, pieces, counted in (
            (AT, (), None), (there, (), None), (AT, [(AT, fabric.jump(AT, there))], None),
            (AT, [(AT, load(there))], None), (STUB, [(STUB, stub)], STUB + 32),
            (STUB, [(STUB, COUNT + fabric.jump(STUB + 24, FAR))], None),
            (AT | 1, [(AT, fabric.jump(AT, FAR))], None),
            (AT, [(AT, fabric.jump(AT, AT))], None), (AT, [(AT, load(0x04000000))], None),
            (AT + 2, [(AT + 2, load(FAR))], None),
            (AT | 1, [(AT, bytes(4) + fabric.jump(AT + 4, FAR))], None),
            (AT, [(AT, COUNT + fabric.jump(AT + 24, FAR))], AT + 128),
        ):
            self.assertFalse(self.leads(entry, pieces, counted), (hex(entry), pieces))

    def test_a_function_keeps_its_entry_in_either_instruction_set(self):
        for entry, kept in ((AT, True), (AT | 1, True), (FAR, False), (AT + 2, False)):
            self.assertEqual(Function("arm9", AT, "x", FAR, entry, None, True).keeps_its_entry, kept)
