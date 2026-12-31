from __future__ import annotations

from unicorn import UC_ARCH_ARM, UC_MODE_ARM, UC_PROT_ALL, UC_PROT_READ, UC_PROT_WRITE, Uc, UcError
from unicorn import arm_const as names

from bench.program import LARGEST_PROGRAM, OURS
from bench.setting import DEVICES, Setting
from bench.states import PAGE, lazy_page

STOP = 0x027FF000
DISPLAY, DISPLAY_END = 0x05000000, 0x08000000
MOST_PAGES = 400
TRANSLATED = 32 << 20
LAST_PAGE = 0xFFFFF000


class Memory:
    def __init__(self, setting: Setting) -> None:
        self.setting = setting
        self.uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        self.uc.ctl_set_tcg_buffer_size(TRANSLATED)
        self.uc.ctl_set_cpu_model(names.UC_CPU_ARM_946)
        for address, content in setting.state.parts:
            self.uc.mem_map(address, len(content))
            self.uc.mem_write(address, content)
        self._forbid(setting.runnable)
        self.uc.mem_map(OURS, LARGEST_PROGRAM)
        self.uc.mem_write(OURS, setting.program)
        self.uc.mem_map(STOP, PAGE)
        for low, high in DEVICES:
            self.uc.mem_map(low, high - low + PAGE - 1 & -PAGE)
        self.pages: set[int] = set()
        self.before: dict[int, int] = {}
        self.is_broken = False
        self.untouched = self.uc.context_save()
        self.forget()

    def forget(self) -> None:
        self.base: dict[int, int] = {}
        self.fault: str | None = None
        self.is_wild = False

    def _forbid(self, runnable: tuple[tuple[int, int], ...]) -> None:
        if not runnable:
            return
        for start, content in self.setting.state.parts:
            self.uc.mem_protect(start, len(content), UC_PROT_READ | UC_PROT_WRITE)
        for low, high in runnable:
            self.uc.mem_protect(low & -PAGE, (high + PAGE - 1 & -PAGE) - (low & -PAGE), UC_PROT_ALL)

    def map_page(self, address: int, size: int) -> bool:
        self.is_wild = self.is_wild or not DISPLAY <= address < DISPLAY_END
        if address + size > LAST_PAGE:
            self.fault = self.fault or "end of the memory"
            return False
        if len(self.pages) >= MOST_PAGES:
            self.fault = "too many pages"
            return False
        for page in {address & -PAGE, address + size - 1 & -PAGE}:
            if page not in self.pages:
                self.uc.mem_map(page, PAGE)
                self.uc.mem_write(page, lazy_page(page))
                self.pages.add(page)
        return True

    def read(self, address: int, size: int) -> bytes:
        try:
            return bytes(self.uc.mem_read(address, size))
        except UcError:
            return b"".join(lazy_page(at & -PAGE)[at % PAGE : at % PAGE + 1] for at in range(address, address + size))

    def pristine(self, address: int, size: int) -> int:
        content = enumerate(self.read(address, size), address)
        return int.from_bytes(bytes(self.before.get(at, byte) for at, byte in content), "little")

    def given(self, address: int, size: int) -> int:
        content = enumerate(self.read(address, size), address)
        return int.from_bytes(bytes(self.base.get(at, byte) for at, byte in content), "little")

    def remember(self, address: int, size: int) -> bool:
        try:
            content = self.uc.mem_read(address, size)
        except UcError:
            if not self.map_page(address, size):
                return False
            content = self.uc.mem_read(address, size)
        for at, byte in enumerate(content, address):
            if at not in self.base:
                self.base[at] = byte
                self.before.setdefault(at, byte)
        return True

    @property
    def is_worn(self) -> bool:
        return self.is_broken or len(self.pages) > MOST_PAGES // 2

    def undo(self) -> None:
        for address, byte in self.before.items():
            self.uc.mem_write(address, bytes((byte,)))
        self.before.clear()
