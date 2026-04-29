# BodePlot-MP720106

BodePlot-MP720106 is a Python-based Bode/FRA measurement application for the Multicomp Pro MP720106 / OWON-like digital oscilloscope.

It uses the oscilloscope internal waveform generator, two oscilloscope channels and USB Deep Memory acquisition to measure frequency response:

- Gain: `20 log10(Vout / Vin)`
- Phase: `phase(Vout) - phase(Vin)`

The software turns the oscilloscope into a low-frequency Frequency Response Analyzer suitable for:

- RC filters
- audio circuits
- amplifier frequency response
- control-loop investigations
- SMPS loop analysis, with proper injection and isolation

This is not an RF VNA and does not measure S-parameters.

## Tested Instrument

Tested with:

```text
multicomp pro,MP720106,2233003,V4.0.0
# BodePlot-MP720106
# BodePlot-MP720106
# BodePlot-MP720106
# BodePlot-MP720106
