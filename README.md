# Image brightness on tiny-gpu

This kernel increases 8-bit grayscale brightness by 50 and saturates at 255. It runs on Adam Majmudar's stock [tiny-gpu](https://github.com/adam-maj/tiny-gpu) at commit `02b6c2ce223f606051a6d3a35ca942fbb1dffde2`. This repository contains the brightness kernel and testbench. Fetch upstream separately for the RTL and simulation helpers.

## Run it

Use Linux with Git, Make, Icarus Verilog, Python 3.11, and [sv2v v0.0.13](https://github.com/zachjs/sv2v/releases/tag/v0.0.13) on PATH. From this repository:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
git clone https://github.com/adam-maj/tiny-gpu.git ../tiny-gpu-upstream
git -C ../tiny-gpu-upstream checkout --detach 02b6c2ce223f606051a6d3a35ca942fbb1dffde2
cp test/* ../tiny-gpu-upstream/test/
cd ../tiny-gpu-upstream
mkdir -p build
make test_matadd
make test_matmul
make test_brightness
```

Check the cocotb pass/fail table. To run the short walkthrough alone, use `TESTCASE=clamp_boundary make test_brightness`. The full run writes benchmark CSV and before/after PNGs to `build/brightness/` in the upstream checkout.

## Mapping and saturation

Python converts the included color fixture to grayscale and flattens it row by row. It sends up to 128 pixels in a launch and reassembles the output tiles in order. Each thread computes `blockIdx * blockDim + threadIdx`, loads its pixel from the first half of data memory, and writes the result at the same index in the second half. A stock 127-thread launch stalled in testing. The host pads a short tile to a multiple of four threads, verifies the padding output, and discards it.

The 8-bit sum wraps at 256. Unsigned division by 206 yields a flag of 1 for pixels 206–255 and 0 otherwise. The kernel multiplies the wrapped sum by one minus the flag and adds 255 times the flag. All threads execute the same instructions. For example, 205 produces a sum of 255 and flag 0. A pixel of 206 gives a wrapped sum of 0 and flag 1, so the output is still 255.

## Correctness and performance

The testbench checks an eight-pixel clamp boundary, all 256 possible pixel values, and inputs of 127, 128, and 129 pixels. Each launch checks input memory and guards after the valid output. The benchmark compares every pixel at both image sizes with a Python reference.

The reported cycle count sums rising edges from assertion of `start` through the edge on which `done` is observed, inclusive. It excludes reset, device-control setup, image conversion, host data preparation and output files. Both sizes use the same source image and full 128-pixel tiles. A 64×64 image takes 32 launches and a 128×128 image takes 128 launches. GitHub Actions uploads the measured CSV, images, and cocotb XML.

| Image | Pixels | Launches | Simulated cycles | Cycles per pixel |
| --- | ---: | ---: | ---: | ---: |
| 64×64 | 4,096 | 32 | 94,944 | 23.18 |
| 128×128 | 16,384 | 128 | 379,776 | 23.18 |

Measured with Icarus Verilog 12.0, sv2v 0.0.13, Python 3.11, and cocotb 1.9.2. Each full tile took 2,967 cycles. The larger image had four times as many full launches and took exactly four times as many simulated cycles.

## Interview walkthrough

1. Run the eight-pixel case and trace pixel 206 through tile indexing, division, wrapped addition, and its output address.
2. Show the 129-pixel test. Explain how thread zero of the second launch processes the last real pixel, what the padding threads do, and how guards detect extra writes.
3. Compare the measured cycle totals. Discuss the two 128-byte buffers, launch overhead, and what you would measure to distinguish memory stalls from arithmetic.
4. Explain what would change for a blur. Each thread would need neighbors across tile boundaries, and in-place stores could overwrite pixels a different thread still needs.

For lab context, start with Aruna Jayasena's [Directed Test Generation for Hardware Validation](https://archlabs.us/papers/journal/jayasena2024directed.pdf), then [HIVE](https://archlabs.us/papers/journal/jayasena2024hive.pdf), and the lab's [stateful AI hardware research](https://archlabs.us/research/ai-hw/).
