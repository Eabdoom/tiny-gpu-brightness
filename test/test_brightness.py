from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge
from PIL import Image

from .helpers.memory import Memory

HERE = Path(__file__).resolve().parent
TILE_SIZE = 128
THREADS_PER_BLOCK = 4
BRIGHTNESS = 50
GUARD = 0xA5
CYCLE_LIMIT = 10_000


class BrightnessSimulation:
    def __init__(self, dut):
        self.dut = dut
        self.program = Memory(dut, 8, 16, 1, "program")
        self.data = Memory(dut, 8, 8, 4, "data")
        with (HERE / "brightness.hex").open() as source:
            self.program.load([int(line.split("#")[0], 16) for line in source])

    async def launch(self, pixels):
        dut = self.dut
        count = len(pixels)
        # The stock partial-block launch can stall. Run complete blocks and discard padding.
        threads = count + (-count % THREADS_PER_BLOCK)
        inputs = list(pixels) + [GUARD] * (TILE_SIZE - count)
        self.data.load(inputs + [GUARD] * TILE_SIZE)

        await FallingEdge(dut.clk)
        dut.start.value = 0
        dut.reset.value = 1
        dut.device_control_write_enable.value = 0

        await FallingEdge(dut.clk)
        dut.reset.value = 0
        dut.device_control_data.value = threads
        dut.device_control_write_enable.value = 1

        await FallingEdge(dut.clk)
        dut.device_control_write_enable.value = 0
        dut.start.value = 1

        for cycles in range(1, CYCLE_LIMIT + 1):
            self.data.run()
            self.program.run()
            await RisingEdge(dut.clk)
            await ReadOnly()
            if dut.done.value == 1:
                break
            await FallingEdge(dut.clk)
        else:
            raise AssertionError(f"{count}-pixel launch exceeded {CYCLE_LIMIT} cycles")

        memory = self.data.memory
        assert memory[:TILE_SIZE] == inputs, "Input region was modified"
        padding = min(255, GUARD + BRIGHTNESS)
        assert memory[TILE_SIZE + count:TILE_SIZE + threads] == [padding] * (threads - count)
        assert memory[TILE_SIZE + threads:] == [GUARD] * (TILE_SIZE - threads), "Output guard was modified"
        return bytes(memory[TILE_SIZE:TILE_SIZE + count]), cycles

    async def check(self, pixels):
        output = bytearray()
        cycles = 0
        for start in range(0, len(pixels), TILE_SIZE):
            tile, tile_cycles = await self.launch(pixels[start:start + TILE_SIZE])
            output.extend(tile)
            cycles += tile_cycles

        for index, (pixel, actual) in enumerate(zip(pixels, output)):
            expected = min(255, pixel + BRIGHTNESS)
            assert actual == expected, f"Pixel {index}: {pixel} produced {actual}, expected {expected}"
        assert len(output) == len(pixels)
        return bytes(output), cycles


async def start_simulation(dut):
    dut.start.value = 0
    dut.reset.value = 1
    dut.device_control_write_enable.value = 0
    dut.device_control_data.value = 0
    cocotb.start_soon(Clock(dut.clk, 10, units="ns").start())
    sim = BrightnessSimulation(dut)
    dut.data_mem_read_ready.value = 0
    dut.data_mem_read_data.value = 0
    dut.data_mem_write_ready.value = 0
    dut.program_mem_read_ready.value = 0
    dut.program_mem_read_data.value = 0
    return sim


@cocotb.test()
async def clamp_boundary(dut):
    sim = await start_simulation(dut)
    pixels = bytes([0, 1, 204, 205, 206, 207, 254, 255])
    output, cycles = await sim.check(pixels)
    dut._log.info("Eight-pixel demo: %s -> %s in %d cycles", list(pixels), list(output), cycles)


@cocotb.test()
async def every_pixel_and_tile_boundaries(dut):
    sim = await start_simulation(dut)
    await sim.check(bytes(range(256)))
    for count in (127, 128, 129):
        await sim.check(bytes((index * 37 + 173) % 256 for index in range(count)))


@cocotb.test()
async def full_images(dut):
    sim = await start_simulation(dut)
    results = Path("build/brightness")
    results.mkdir(parents=True, exist_ok=True)
    rows = ["size,pixels,launches,cycles,cycles_per_pixel"]
    with Image.open(HERE / "brightness_input.ppm") as source:
        grayscale = source.convert("L")
        for size in (64, 128):
            image = grayscale.resize((size, size), Image.Resampling.BOX)
            pixels = image.tobytes()
            output, cycles = await sim.check(pixels)
            launches = (len(pixels) + TILE_SIZE - 1) // TILE_SIZE
            rows.append(f"{size}x{size},{len(pixels)},{launches},{cycles},{cycles / len(pixels):.6f}")
            dut._log.info("%s", rows[-1])
            image.save(results / f"before-{size}.png")
            Image.frombytes("L", image.size, output).save(results / f"after-{size}.png")
    (results / "benchmark.csv").write_text("\n".join(rows) + "\n", encoding="ascii")
