from player.emulator import PROTOCOL

TEXT = f"""The emulator driver, protocol {PROTOCOL}

A driver is a program started without argument. It reads one order per line on its standard
input and answers each with one line: OK, then what is written below, or ERR and a reason.
Its first line, before any order, is READY protocol={PROTOCOL}. It answers BYE to quit and leaves
with the status 0. Two runs of the same orders give the same answers: no clock, no random
number, no translated code whose cycles differ.

Numbers are decimal; offsets, addresses, key masks and bytes are hexadecimal, bytes in lower
case. A path is the rest of the line. Frames are counted since the console started, or as the
loaded state says.

before the console starts
  open <path>                     reads a ROM                                    size=<bytes>
  patch <offset> <bytes>          writes into the ROM held in memory             bytes=<count>
  save <path>                     gives the cartridge its save                   size=<bytes>
  boot                            starts the console on the ROM                  frame=<frame>
once it has started
  load-state <path>               takes a state of the emulator                  frame=<frame>
  step <frames>                   plays, from 1 to 3600 frames                   frame=<frame>
  keys <mask>                     keys held, bit 0 first: a b select start
                                  right left up down r l x y
  touch <x> <y>, release          the stylus on the lower screen
  read <region> <offset> <count>  at most 1 MiB                                  <bytes>
  write <region> <offset> <bytes>                                                bytes=<count>
  picture                         both screens, upper one first, 256 by 384
                                  points of three bytes: red, green, blue        <bytes>
  info                            frame=<frame> save=<length of the save>
  await <instruction> <count> and count times <address> <mask> <value>
                                  forgets the held memories, then holds two:
                                  rest, the first time that the ARM9 stops to wait for an
                                  interrupt, or if it is already stopped, while each word at
                                  an address, masked, has its value;
                                  point, the first time that the instruction reads a register
                                  of the console. The answer is that of held
  held                            rest=<held> point=<held>, where held is none or
                                  <frame>:<stack pointer>:<stack pointer of the interrupts>
  trace <address> <count>         watches the writes into a place, 0 bytes to stop
  writes                          gives them and forgets them: count=<writes> dropped=<writes>,
                                  then for each a space and
                                  <source>:<frame>:<address>:<size>:<value>:<pc>:<lr>
                                  where the source is arm9, dma9 or arm7
  pace <elapsed> <wanted>         watches the main loop by two words of the main memory: the
                                  refreshes since its last turn, raised by the interrupt of the
                                  refresh, and those that a turn takes. A turn ends when the ARM9
                                  writes 0 in the first out of an interrupt, after it has read it
                                  there; it has done its work at the first of these reads
  turns                           gives the turns ended and forgets them: count=<turns>
                                  dropped=<turns> open=<frame>:<wanted>:<elapsed>, as they are now,
                                  then for each a space and
                                  <frame>:<wanted>:<elapsed>:<elapsed, its work done>:<cycles of
                                  33.5 MHz from the last refresh counted to there>
  quit                            leaves

regions: main, 4 MiB at 0x02000000; itcm, 32 KiB at 0x01ff8000; dtcm, 16 KiB at 0x027e0000;
save, the memory of the cartridge; and the same names after rest- or point-, to read what was
held. The numbers of trace, writes, pace and held, frames, counts and sizes apart, have eight
lower case digits; those of turns are decimal. The client writes at most 16 KiB at a time, and
never sends an order before the answer to the one before.
"""
