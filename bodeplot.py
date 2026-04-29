#!/usr/bin/env python3
# bode_usb_deepmem_gui.py
#
# Prima versiune GUI pentru Bode Plotter:
#   - Python + PyQt5 + Matplotlib
#   - USB PyUSB
#   - Deep Memory 100K
#   - grafic live Gain + Phase
#
# Rulare recomandată:
#   cd ~/proiecte/lab/BodePlot/Teste
#   sudo $(which python3) bode_usb_deepmem_gui.py
#
# Păstrează osciloscopul pe DEPMEM = 100K.

import sys
import os
import subprocess
import html
import webbrowser
from datetime import datetime

APP_ROOT = "/opt/BodePlot"
APP_BIN_DIR = "/opt/BodePlot/bin"
APP_SETTINGS_DIR = "/opt/BodePlot/settings"
APP_SAVED_DIR = os.path.expanduser("~/BodePlot/saved")

os.makedirs(APP_SETTINGS_DIR, exist_ok=True)
os.makedirs(APP_SAVED_DIR, exist_ok=True)
import time
import json
import struct
import math
import csv
from datetime import datetime
from pathlib import Path

import numpy as np
import usb.core
import usb.util

from PyQt5 import QtCore, QtWidgets
from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure


# =========================================================
# CONFIGURARE IMPLICITĂ
# =========================================================

VID = 0x5345
PID = 0x1234

EP_IN = 0x81
EP_OUT = 0x03

TIMEOUT_MS = 5000

BAD_VALUES = {-4000, 20000, -31616}

VERTICAL_SCALES = [
    "5mV", "10mV", "20mV", "50mV",
    "100mV", "200mV", "500mV",
    "1V", "2V", "5V",
]

TIMEBASES = [
    ("2.0ns", 2e-9), ("5.0ns", 5e-9), ("10ns", 10e-9),
    ("20ns", 20e-9), ("50ns", 50e-9),
    ("100ns", 100e-9), ("200ns", 200e-9), ("500ns", 500e-9),
    ("1.0us", 1e-6), ("2.0us", 2e-6), ("5.0us", 5e-6),
    ("10us", 10e-6), ("20us", 20e-6), ("50us", 50e-6),
    ("100us", 100e-6), ("200us", 200e-6), ("500us", 500e-6),
    ("1.0ms", 1e-3), ("2.0ms", 2e-3), ("5.0ms", 5e-3),
    ("10ms", 10e-3), ("20ms", 20e-3), ("50ms", 50e-3),
    ("100ms", 100e-3), ("200ms", 200e-3), ("500ms", 500e-3),
    ("1.0s", 1.0), ("2.0s", 2.0), ("5.0s", 5.0), ("10s", 10.0),
]


# =========================================================
# FUNCȚII USB
# =========================================================

def open_scope_usb():
    dev = usb.core.find(idVendor=VID, idProduct=PID)
    if dev is None:
        raise RuntimeError("Nu am găsit osciloscopul USB 5345:1234.")

    try:
        if dev.is_kernel_driver_active(0):
            dev.detach_kernel_driver(0)
    except Exception:
        pass

    dev.set_configuration()
    usb.util.claim_interface(dev, 0)
    return dev


def close_scope_usb(dev):
    try:
        usb.util.release_interface(dev, 0)
    except Exception:
        pass
    usb.util.dispose_resources(dev)


def drain_input(dev):
    while True:
        try:
            dev.read(EP_IN, 8192, timeout=100)
        except Exception:
            break


def write_cmd(dev, cmd, delay=0.25):
    dev.write(EP_OUT, (cmd + "\n").encode("ascii"), timeout=TIMEOUT_MS)
    time.sleep(delay)


def read_response(dev, max_total=50_000_000):
    data = bytearray()
    expected_total = None

    while True:
        try:
            chunk = dev.read(EP_IN, 8192, timeout=TIMEOUT_MS)
            b = bytes(chunk)
            data.extend(b)

            if data.endswith(b"->\n") or data.endswith(b"->"):
                break

            if len(data) >= 4 and expected_total is None:
                n = int.from_bytes(data[:4], "little")
                if 0 < n <= max_total:
                    expected_total = n + 4

            if expected_total is not None and len(data) >= expected_total:
                break

        except usb.core.USBTimeoutError:
            break

    return bytes(data)


def query_raw(dev, cmd, delay=0.3, max_total=50_000_000):
    drain_input(dev)
    write_cmd(dev, cmd, delay=delay)
    return read_response(dev, max_total=max_total)


def query_text(dev, cmd, delay=0.5):
    raw = query_raw(dev, cmd, delay=delay)
    text = raw.decode("utf-8", errors="replace").strip()
    if text.endswith("->"):
        text = text[:-2].strip()
    return text


# =========================================================
# UTILITARE ANALIZĂ
# =========================================================

def scale_to_float_v(scale_text):
    s = str(scale_text).strip().lower()
    if s.endswith("mv"):
        return float(s[:-2]) * 1e-3
    if s.endswith("v"):
        return float(s[:-1])
    raise ValueError(f"Nu înțeleg vertical scale: {scale_text}")


def parse_scale_to_volts_per_div(scale_text):
    return scale_to_float_v(scale_text)


def normalize_scale_label(scale_text):
    value = scale_to_float_v(scale_text)
    return min(VERTICAL_SCALES, key=lambda lab: abs(scale_to_float_v(lab) - value))


def scale_index(scale_text):
    return VERTICAL_SCALES.index(normalize_scale_label(scale_text))


def choose_better_vertical_scale(current_scale, vpp_counts, min_counts, max_counts):
    idx = scale_index(current_scale)

    if vpp_counts < min_counts:
        return VERTICAL_SCALES[max(0, idx - 1)]

    if vpp_counts > max_counts:
        return VERTICAL_SCALES[min(len(VERTICAL_SCALES) - 1, idx + 1)]

    return VERTICAL_SCALES[idx]


def parse_samplerate(text):
    s = str(text).strip().replace("(", "").replace(")", "").replace("/s", "").replace("S", "")
    s = s.strip().upper()

    mult = 1.0
    if s.endswith("G"):
        mult = 1e9
        s = s[:-1]
    elif s.endswith("M"):
        mult = 1e6
        s = s[:-1]
    elif s.endswith("K"):
        mult = 1e3
        s = s[:-1]

    return float(s) * mult


def deepmem_sample_rate_from_head(head):
    sr = head.get("SAMPLE", {}).get("SAMPLERATE")
    if sr:
        return parse_samplerate(sr)
    return None


def remove_offset_median(x):
    med = np.median(x)
    return x - med, med


def percentile_vpp(x, p_low=1.0, p_high=99.0):
    lo = np.percentile(x, p_low)
    hi = np.percentile(x, p_high)
    return float(hi - lo), float(lo), float(hi)


def normalize_phase(angle_deg):
    return float((angle_deg + 180) % 360 - 180)


def repair_bad_values_np(x):
    y = np.array(x, dtype=np.float64).copy()
    n = len(y)

    if n == 0:
        return y

    bad_mask = np.zeros(n, dtype=bool)

    for bad in BAD_VALUES:
        bad_mask |= (y == bad)

    valid = ~bad_mask
    if not np.any(valid):
        return np.zeros_like(y)

    med = np.median(y[valid])
    mad = np.median(np.abs(y[valid] - med))

    if mad > 0:
        bad_mask |= np.abs(y - med) > 12.0 * mad

    if not np.any(bad_mask):
        return y

    good_idx = np.where(~bad_mask)[0]
    bad_idx = np.where(bad_mask)[0]

    if len(good_idx) == 0:
        return np.zeros_like(y)

    y[bad_idx] = np.interp(bad_idx, good_idx, y[good_idx])
    return y


def log_sweep(f_start, f_stop, points_per_decade):
    decades = math.log10(f_stop / f_start)
    total_points = int(round(decades * points_per_decade))
    return [f_start * (10 ** (i / points_per_decade)) for i in range(total_points + 1)]


def choose_timebase(freq_hz, screen_cycles):
    h_scale_coeff = screen_cycles / 10.0
    target = h_scale_coeff / freq_hz
    label, value = min(TIMEBASES, key=lambda item: abs(item[1] - target))
    return label, value, target


# =========================================================
# DEEP MEMORY
# =========================================================

def read_deepmem_all(dev):
    write_cmd(dev, ":RUNning STOP", delay=0.5)
    time.sleep(0.3)

    raw = query_raw(dev, ":DATA:WAVE:DEPMem:ALL?", delay=0.5, max_total=20_000_000)

    # Repornim achiziția ca să nu rămână ecranul blocat.
    write_cmd(dev, ":RUNning RUN", delay=0.2)

    if len(raw) < 8:
        raise RuntimeError(f"DEPMem prea scurt: {len(raw)} bytes")

    declared_payload = int.from_bytes(raw[:4], "little")
    payload = raw[4:]

    if len(payload) < declared_payload:
        raise RuntimeError(
            f"DEPMem incomplet. Declarat={declared_payload}, primit={len(payload)}. "
            "Folosește DEPMEM=100K."
        )

    header_len = int.from_bytes(payload[:4], "little")
    if header_len <= 0 or header_len > len(payload) - 4:
        raise RuntimeError(f"Header DEPMem invalid: {header_len}")

    header_bytes = payload[4:4 + header_len]
    data_bytes = payload[4 + header_len:4 + declared_payload]

    head = json.loads(header_bytes.decode("utf-8", errors="replace").strip())

    if len(data_bytes) % 2:
        data_bytes = data_bytes[:-1]

    samples = np.array(
        struct.unpack("<" + "h" * (len(data_bytes) // 2), data_bytes),
        dtype=np.float64
    )

    if len(samples) < 20:
        raise RuntimeError("Prea puține sample-uri în DEPMem.")

    mid = len(samples) // 2
    ch1 = samples[:mid]
    ch2 = samples[mid:]

    # Primele 2 valori din fiecare canal sunt valori interne.
    if len(ch1) > 2:
        ch1 = ch1[2:]
    if len(ch2) > 2:
        ch2 = ch2[2:]

    ch1 = repair_bad_values_np(ch1)
    ch2 = repair_bad_values_np(ch2)

    return head, ch1, ch2


def calc_gain_robust(head, ch1, ch2):
    ch1c, _ = remove_offset_median(ch1)
    ch2c, _ = remove_offset_median(ch2)

    vpp1_counts, _, _ = percentile_vpp(ch1c, 1, 99)
    vpp2_counts, _, _ = percentile_vpp(ch2c, 1, 99)

    ch1_scale_text = head["CHANNEL"][0]["SCALE"]
    ch2_scale_text = head["CHANNEL"][1]["SCALE"]

    ch1_vdiv = parse_scale_to_volts_per_div(ch1_scale_text)
    ch2_vdiv = parse_scale_to_volts_per_div(ch2_scale_text)

    vpp1_rel = vpp1_counts * ch1_vdiv
    vpp2_rel = vpp2_counts * ch2_vdiv

    gain_db = None
    if vpp1_rel > 0 and vpp2_rel > 0:
        gain_db = 20.0 * math.log10(vpp2_rel / vpp1_rel)

    return {
        "vpp1_counts": vpp1_counts,
        "vpp2_counts": vpp2_counts,
        "vpp1_rel": vpp1_rel,
        "vpp2_rel": vpp2_rel,
        "gain_db": gain_db,
        "ch1_scale": ch1_scale_text,
        "ch2_scale": ch2_scale_text,
    }


def calc_phase_lockin_deepmem(freq_cmd_hz, head, ch1, ch2):
    x1, _ = remove_offset_median(ch1)
    x2, _ = remove_offset_median(ch2)

    n = min(len(x1), len(x2))
    x1 = np.asarray(x1[:n], dtype=float)
    x2 = np.asarray(x2[:n], dtype=float)

    fs = deepmem_sample_rate_from_head(head)
    if not fs or fs <= 0:
        raise RuntimeError("Nu pot determina samplerate din DEPMem header.")

    w = np.hanning(n)
    t = np.arange(n, dtype=float) / fs
    ref = np.exp(-1j * 2.0 * np.pi * float(freq_cmd_hz) * t)

    C1 = np.sum((x1 * w) * ref)
    C2 = np.sum((x2 * w) * ref)

    ph1 = normalize_phase(np.angle(C1, deg=True))
    ph2 = normalize_phase(np.angle(C2, deg=True))
    dphi = normalize_phase(ph2 - ph1)

    ch1_vdiv = parse_scale_to_volts_per_div(head["CHANNEL"][0]["SCALE"])
    ch2_vdiv = parse_scale_to_volts_per_div(head["CHANNEL"][1]["SCALE"])

    amp1_rel = abs(C1) * ch1_vdiv
    amp2_rel = abs(C2) * ch2_vdiv

    gain_fft_db = None
    if amp1_rel > 0 and amp2_rel > 0:
        gain_fft_db = 20.0 * math.log10(amp2_rel / amp1_rel)

    return {
        "fft_bin": 0,
        "fft_freq_hz": float(freq_cmd_hz),
        "phase_deg": dphi,
        "gain_fft_db": gain_fft_db,
        "phase_method": "usb_deepmem_lockin_exact_freq",
        "sample_rate": fs,
        "screen_sample_rate": None,
        "dominant_bin": 0,
    }


def calc_zero_cross_phase(freq_cmd_hz, head, ch1, ch2):
    x1, _ = remove_offset_median(ch1)
    x2, _ = remove_offset_median(ch2)

    def crossings(x):
        out = []
        for i in range(len(x) - 1):
            if x[i] <= 0 and x[i + 1] > 0:
                denom = x[i + 1] - x[i]
                frac = -x[i] / denom if denom != 0 else 0.0
                out.append(i + frac)
        return np.array(out, dtype=float)

    c1 = crossings(x1)
    c2 = crossings(x2)

    if len(c1) == 0 or len(c2) == 0:
        return None

    pairs = min(len(c1), len(c2))
    delta_samples = np.mean(c2[:pairs] - c1[:pairs])

    fs = deepmem_sample_rate_from_head(head)
    if not fs:
        return None

    delta_t = delta_samples / fs
    return normalize_phase(360.0 * freq_cmd_hz * delta_t)


def median_ignore_none(values):
    vals = [v for v in values if v is not None and not (isinstance(v, float) and np.isnan(v))]
    if not vals:
        return None
    return float(np.median(vals))


def std_ignore_none(values):
    vals = [v for v in values if v is not None and not (isinstance(v, float) and np.isnan(v))]
    if len(vals) < 2:
        return 0.0 if len(vals) == 1 else None
    return float(np.std(vals, ddof=1))


# =========================================================
# WORKER THREAD
# =========================================================

class SweepWorker(QtCore.QThread):
    point_ready = QtCore.pyqtSignal(dict)
    status = QtCore.pyqtSignal(str)
    finished_ok = QtCore.pyqtSignal(str, str)
    failed = QtCore.pyqtSignal(str)

    def __init__(self, params):
        super().__init__()
        self.params = params
        self.stop_requested = False
        self.rows = []

    def request_stop(self):
        self.stop_requested = True

    def setup_scope(self, dev):
        commands = [
            ":RUNning RUN",
            ":CH1:DISPlay ON",
            ":CH2:DISPlay ON",
            f":CH1:COUPling {self.params['coupling']}",
            f":CH2:COUPling {self.params['coupling']}",
            ":CH1:PROBe 1X",
            ":CH2:PROBe 1X",
            ":CH1:OFFSet 0",
            ":CH2:OFFSet 0",
            f":CH1:SCALe {self.params['ch_scale']}",
            f":CH2:SCALe {self.params['ch_scale']}",
        ]

        for cmd in commands:
            self.status.emit(cmd)
            write_cmd(dev, cmd, delay=0.25)

    def setup_generator(self, dev):
        commands = [
            ":CHANnel CH1",
            ":CHANnel:CH1 ON",
            ":FUNCtion SINE",
            f":FUNCtion:AMPLitude {self.params['amplitude']}",
            f":FUNCtion:OFFSet {self.params['offset']}",
        ]

        for cmd in commands:
            self.status.emit(cmd)
            write_cmd(dev, cmd, delay=0.25)

    def set_frequency_and_timebase(self, dev, freq_hz, last_tb):
        tb_label, _, tb_target = choose_timebase(freq_hz, self.params["screen_cycles"])

        self.status.emit(
            f"f={freq_hz:.3f} Hz, timebase={tb_label}, "
            f"target={tb_target:g}s/div, ecran≈{self.params['screen_cycles']:g} perioade"
        )

        write_cmd(dev, f":FUNCtion:FREQuency {freq_hz}", delay=0.6)

        if tb_label != last_tb:
            self.status.emit(f":HORIzontal:SCALe {tb_label}")
            write_cmd(dev, f":HORIzontal:SCALe {tb_label}", delay=0.7)

        write_cmd(dev, ":RUNning RUN", delay=0.1)
        time.sleep(self.params["settle_s"])

        return tb_label

    def autoscale_vertical_once(self, dev, channel, current_scale, vpp_counts):
        if not self.params["autoscale"]:
            return current_scale, False

        old_scale = normalize_scale_label(current_scale)
        new_scale = choose_better_vertical_scale(
            old_scale,
            vpp_counts,
            self.params["autoscale_min_counts"],
            self.params["autoscale_max_counts"],
        )

        if new_scale != old_scale:
            cmd = f":CH{channel}:SCALe {new_scale}"
            self.status.emit(f"{cmd}   autoscale CH{channel}, vpp_counts={vpp_counts:.1f}")
            write_cmd(dev, cmd, delay=0.7)
            return new_scale, True

        return old_scale, False

    def autoscale_vertical_until_ok(self, dev, max_passes=4):
        last_head = None

        for _ in range(max_passes):
            if self.stop_requested:
                return last_head

            head, ch1, ch2 = read_deepmem_all(dev)
            last_head = head

            ch1c, _ = remove_offset_median(ch1)
            ch2c, _ = remove_offset_median(ch2)

            vpp1, _, _ = percentile_vpp(ch1c, 1, 99)
            vpp2, _, _ = percentile_vpp(ch2c, 1, 99)

            ch1_scale = head["CHANNEL"][0]["SCALE"]
            ch2_scale = head["CHANNEL"][1]["SCALE"]

            _, changed1 = self.autoscale_vertical_once(dev, 1, ch1_scale, vpp1)
            _, changed2 = self.autoscale_vertical_once(dev, 2, ch2_scale, vpp2)

            if not changed1 and not changed2:
                return last_head

            time.sleep(0.4)

        return last_head

    def measure_once(self, dev, freq):
        head, ch1, ch2 = read_deepmem_all(dev)

        gain_info = calc_gain_robust(head, ch1, ch2)
        phase_info = calc_phase_lockin_deepmem(freq, head, ch1, ch2)
        zc_phase = calc_zero_cross_phase(freq, head, ch1, ch2)

        return {
            "freq_hz": freq,
            "timebase": head.get("TIMEBASE", {}).get("SCALE", ""),
            "samplerate": phase_info.get("sample_rate"),
            "ch1_scale": gain_info["ch1_scale"],
            "ch2_scale": gain_info["ch2_scale"],
            "vpp1_counts": gain_info["vpp1_counts"],
            "vpp2_counts": gain_info["vpp2_counts"],
            "vpp1_rel": gain_info["vpp1_rel"],
            "vpp2_rel": gain_info["vpp2_rel"],
            "gain_db": gain_info["gain_db"],
            "gain_fft_db": phase_info["gain_fft_db"],
            "fft_bin": phase_info["fft_bin"],
            "fft_freq_hz": phase_info["fft_freq_hz"],
            "phase_deg": phase_info["phase_deg"],
            "phase_zero_cross_deg": zc_phase,
            "phase_method": phase_info["phase_method"],
            "dominant_bin": phase_info.get("dominant_bin"),
            "screen_sample_rate": phase_info.get("screen_sample_rate"),
            "datalen": int(head.get("SAMPLE", {}).get("DATALEN", len(ch1))),
        }

    def measure_point_median(self, dev, freq, repeats):
        measurements = []

        for r in range(repeats):
            if self.stop_requested:
                break

            try:
                measurements.append(self.measure_once(dev, freq))
            except Exception as e:
                self.status.emit(f"repeat {r + 1}/{repeats} EROARE: {e}")

            time.sleep(0.1)

        if not measurements:
            raise RuntimeError("Nu am obținut nicio măsurare validă.")

        out = dict(measurements[-1])

        gain_values = [m.get("gain_db") for m in measurements]
        gain_fft_values = [m.get("gain_fft_db") for m in measurements]
        phase_values = [m.get("phase_deg") for m in measurements]
        zc_values = [m.get("phase_zero_cross_deg") for m in measurements]

        out["gain_db"] = median_ignore_none(gain_values)
        out["gain_db_std"] = std_ignore_none(gain_values)
        out["gain_fft_db"] = median_ignore_none(gain_fft_values)
        out["gain_fft_db_std"] = std_ignore_none(gain_fft_values)
        out["phase_deg"] = median_ignore_none(phase_values)
        out["phase_deg_std"] = std_ignore_none(phase_values)
        out["phase_zero_cross_deg"] = median_ignore_none(zc_values)
        out["repeats"] = len(measurements)

        return out

    def save_results(self):
        filename = "bode_usb_deepmem_gui_" + datetime.now().strftime("%Y%m%d_%H%M%S") + ".csv"

        fieldnames = [
            "freq_hz",
            "timebase",
            "samplerate",
            "ch1_scale",
            "ch2_scale",
            "vpp1_counts",
            "vpp2_counts",
            "vpp1_rel",
            "vpp2_rel",
            "gain_db",
            "gain_db_std",
            "gain_fft_db",
            "gain_fft_db_std",
            "fft_bin",
            "fft_freq_hz",
            "phase_deg",
            "phase_deg_std",
            "phase_zero_cross_deg",
            "phase_method",
            "dominant_bin",
            "screen_sample_rate",
            "datalen",
            "repeats",
        ]

        with open(filename, "w", newline="") as fp:
            wr = csv.DictWriter(fp, fieldnames=fieldnames, extrasaction="ignore")
            wr.writeheader()
            wr.writerows(self.rows)

        return filename

    def run(self):
        dev = None

        try:
            dev = open_scope_usb()
            idn = query_text(dev, "*IDN?", delay=0.5)
            self.status.emit(f"IDN: {idn}")

            self.setup_scope(dev)
            self.setup_generator(dev)

            freqs = log_sweep(
                self.params["f_start"],
                self.params["f_stop"],
                self.params["points_per_decade"],
            )

            last_tb = None

            for i, freq in enumerate(freqs, 1):
                if self.stop_requested:
                    self.status.emit("Măsurare oprită de utilizator.")
                    break

                last_tb = self.set_frequency_and_timebase(dev, freq, last_tb)

                if self.params["autoscale"]:
                    self.autoscale_vertical_until_ok(dev, max_passes=4)
                    write_cmd(dev, ":RUNning RUN", delay=0.2)
                    time.sleep(0.5)

                row = self.measure_point_median(dev, freq, self.params["repeats"])
                row["timebase"] = last_tb
                row["index"] = i
                row["total"] = len(freqs)

                self.rows.append(row)
                self.point_ready.emit(row)

                self.status.emit(
                    f"[{i:02d}/{len(freqs)}] "
                    f"f={freq:.2f} Hz  "
                    f"Gain={row['gain_db']:.3f} dB  "
                    f"Phase={row['phase_deg']:.3f}°  "
                    f"tb={last_tb}"
                )

            try:
                write_cmd(dev, ":RUNning RUN", delay=0.2)
            except Exception:
                pass

            csv_name = self.save_results() if self.rows else ""
            png_name = ""

            self.finished_ok.emit(csv_name, png_name)

        except Exception as e:
            self.failed.emit(str(e))

        finally:
            if dev is not None:
                try:
                    write_cmd(dev, ":RUNning RUN", delay=0.1)
                except Exception:
                    pass
                close_scope_usb(dev)


# =========================================================
# GUI
# =========================================================

class BodeCanvas(FigureCanvas):
    def __init__(self):
        self.fig = Figure(figsize=(9, 6), tight_layout=True)
        super().__init__(self.fig)

        self.ax_gain = self.fig.add_subplot(211)
        self.ax_phase = self.fig.add_subplot(212, sharex=self.ax_gain)

        self.ax_gain.set_title("Bode Plot - USB DeepMem 100K")
        self.ax_gain.set_ylabel("Gain [dB]")
        self.ax_gain.grid(True, which="both")

        self.ax_phase.set_xscale("log")
        self.ax_phase.set_xlabel("Frecvență [Hz]")
        self.ax_phase.set_ylabel("Fază [deg]")
        self.ax_phase.grid(True, which="both")

        self.gain_line, = self.ax_gain.plot([], [], marker="o", linestyle="-", label="Gain")
        self.phase_line, = self.ax_phase.plot([], [], marker="o", linestyle="-", label="Phase")

        self.ax_gain.legend()
        self.ax_phase.legend()

        self.rows = []

    def clear_plot(self):
        self.rows = []
        self.gain_line.set_data([], [])
        self.phase_line.set_data([], [])
        self.ax_gain.relim()
        self.ax_gain.autoscale_view()
        self.ax_phase.relim()
        self.ax_phase.autoscale_view()
        self.draw_idle()

    def add_point(self, row):
        self.rows.append(row)

        valid = [
            r for r in self.rows
            if r.get("gain_db") is not None and r.get("phase_deg") is not None
        ]

        freqs = [r["freq_hz"] for r in valid]
        gains = [r["gain_db"] for r in valid]
        phases = [r["phase_deg"] for r in valid]

        self.gain_line.set_data(freqs, gains)
        self.phase_line.set_data(freqs, phases)

        self.ax_gain.relim()
        self.ax_gain.autoscale_view()
        self.ax_phase.relim()
        self.ax_phase.autoscale_view()

        self.draw_idle()

    def save_png(self, filename):
        self.fig.savefig(filename, dpi=150)


class MainWindow(QtWidgets.QMainWindow):
    def __init__(self):
        super().__init__()

        self.setWindowTitle("Bode USB DeepMem - PyQt5")
        self.resize(1200, 760)

        self.worker = None
        self.last_csv = ""
        self.last_png = ""
        self.last_rows = []

        self.tabs = QtWidgets.QTabWidget()
        self.setCentralWidget(self.tabs)

        # -------------------------------------------------
        # TAB 1: Measure
        # -------------------------------------------------
        self.measure_tab = QtWidgets.QWidget()
        measure_layout = QtWidgets.QHBoxLayout(self.measure_tab)

        self.controls = self.build_controls()
        measure_layout.addWidget(self.controls, 0)

        right_panel = QtWidgets.QWidget()
        right_layout = QtWidgets.QVBoxLayout(right_panel)

        self.canvas = BodeCanvas()
        right_layout.addWidget(self.canvas, 3)

        self.table = self.build_results_table()
        right_layout.addWidget(self.table, 1)

        measure_layout.addWidget(right_panel, 1)

        self.tabs.addTab(self.measure_tab, "Measure")

        # -------------------------------------------------
        # TAB 2: Files
        # -------------------------------------------------
        self.files_tab = self.build_files_tab()
        self.tabs.addTab(self.files_tab, "Files")

        # -------------------------------------------------
        # TAB 3: Instrument
        # -------------------------------------------------
        self.instrument_tab = self.build_instrument_tab()
        self.tabs.addTab(self.instrument_tab, "Instrument")

        self.status_label = QtWidgets.QLabel("Gata.")
        self.statusBar().addWidget(self.status_label, 1)

    def build_files_tab(self):
        tab = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(tab)

        box = QtWidgets.QGroupBox("Fișiere rezultate")
        form = QtWidgets.QFormLayout(box)

        self.csv_path_edit = QtWidgets.QLineEdit()
        self.csv_path_edit.setReadOnly(True)

        self.png_path_edit = QtWidgets.QLineEdit()
        self.png_path_edit.setReadOnly(True)

        form.addRow("Ultimul CSV", self.csv_path_edit)
        form.addRow("Ultimul PNG", self.png_path_edit)

        self.files_open_folder_btn = QtWidgets.QPushButton("Open Folder")
        self.files_save_png_btn = QtWidgets.QPushButton("Save PNG Manual")
        self.files_export_report_btn = QtWidgets.QPushButton("Export HTML Report")
        self.files_clear_paths_btn = QtWidgets.QPushButton("Clear Paths")

        self.files_open_folder_btn.clicked.connect(self.open_output_folder)
        self.files_save_png_btn.clicked.connect(self.save_png_manual)
        self.files_export_report_btn.clicked.connect(self.export_html_report)
        self.files_clear_paths_btn.clicked.connect(self.clear_file_paths)

        btn_layout = QtWidgets.QHBoxLayout()
        btn_layout.addWidget(self.files_open_folder_btn)
        btn_layout.addWidget(self.files_save_png_btn)
        btn_layout.addWidget(self.files_export_report_btn)
        btn_layout.addWidget(self.files_clear_paths_btn)

        layout.addWidget(box)
        layout.addLayout(btn_layout)
        layout.addStretch(1)

        return tab

    def build_instrument_tab(self):
        tab = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(tab)

        box = QtWidgets.QGroupBox("Instrument")
        form = QtWidgets.QFormLayout(box)

        self.instrument_idn_edit = QtWidgets.QLineEdit()
        self.instrument_idn_edit.setReadOnly(True)

        form.addRow("*IDN?", self.instrument_idn_edit)

        self.test_connection_btn = QtWidgets.QPushButton("Test Connection")
        self.scope_run_btn = QtWidgets.QPushButton("Scope RUN")
        self.scope_stop_btn = QtWidgets.QPushButton("Scope STOP")
        self.generator_off_btn = QtWidgets.QPushButton("Generator OFF")

        self.test_connection_btn.clicked.connect(self.test_connection)
        self.scope_run_btn.clicked.connect(lambda: self.send_simple_scope_command(":RUNning RUN"))
        self.scope_stop_btn.clicked.connect(lambda: self.send_simple_scope_command(":RUNning STOP"))
        self.generator_off_btn.clicked.connect(lambda: self.send_simple_scope_command(":CHANnel:CH1 OFF"))

        btn_layout = QtWidgets.QGridLayout()
        btn_layout.addWidget(self.test_connection_btn, 0, 0)
        btn_layout.addWidget(self.scope_run_btn, 0, 1)
        btn_layout.addWidget(self.scope_stop_btn, 1, 0)
        btn_layout.addWidget(self.generator_off_btn, 1, 1)

        layout.addWidget(box)
        layout.addLayout(btn_layout)
        layout.addStretch(1)

        return tab

    def build_results_table(self):
        table = QtWidgets.QTableWidget()
        table.setColumnCount(6)
        table.setHorizontalHeaderLabels([
            "Freq [Hz]",
            "Gain [dB]",
            "Phase [deg]",
            "CH1",
            "CH2",
            "Timebase",
        ])

        table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        table.verticalHeader().setVisible(False)

        header = table.horizontalHeader()
        header.setStretchLastSection(True)
        header.setSectionResizeMode(QtWidgets.QHeaderView.ResizeToContents)

        table.setMinimumHeight(170)
        return table

    def build_controls(self):
        box = QtWidgets.QGroupBox("Setări măsurare")
        layout = QtWidgets.QFormLayout(box)

        self.f_start = QtWidgets.QDoubleSpinBox()
        self.f_start.setRange(0.001, 1e9)
        self.f_start.setDecimals(3)
        self.f_start.setValue(10.0)

        self.f_stop = QtWidgets.QDoubleSpinBox()
        self.f_stop.setRange(0.001, 1e9)
        self.f_stop.setDecimals(3)
        self.f_stop.setValue(100000.0)

        self.points_dec = QtWidgets.QSpinBox()
        self.points_dec.setRange(1, 100)
        self.points_dec.setValue(10)

        self.repeats = QtWidgets.QSpinBox()
        self.repeats.setRange(1, 20)
        self.repeats.setValue(1)

        self.amplitude = QtWidgets.QDoubleSpinBox()
        self.amplitude.setRange(0.001, 20.0)
        self.amplitude.setDecimals(3)
        self.amplitude.setValue(1.0)

        self.offset = QtWidgets.QDoubleSpinBox()
        self.offset.setRange(-20.0, 20.0)
        self.offset.setDecimals(3)
        self.offset.setValue(0.0)

        self.screen_cycles = QtWidgets.QDoubleSpinBox()
        self.screen_cycles.setRange(0.5, 10.0)
        self.screen_cycles.setDecimals(2)
        self.screen_cycles.setValue(1.5)

        self.settle = QtWidgets.QDoubleSpinBox()
        self.settle.setRange(0.1, 10.0)
        self.settle.setDecimals(2)
        self.settle.setValue(1.2)

        self.autoscale = QtWidgets.QCheckBox("Autoscale vertical")
        self.autoscale.setChecked(True)

        self.ch_scale = QtWidgets.QComboBox()
        self.ch_scale.addItems(VERTICAL_SCALES)
        self.ch_scale.setCurrentText("200mV")

        self.coupling = QtWidgets.QComboBox()
        self.coupling.addItems(["AC", "DC"])
        self.coupling.setCurrentText("AC")

        self.preset_combo = QtWidgets.QComboBox()
        self.preset_combo.addItems([
            "Custom",
            "RC / Audio 10 Hz - 100 kHz",
            "Audio 20 Hz - 20 kHz",
            "SMPS Loop 10 Hz - 100 kHz",
            "Fast Check 100 Hz - 10 kHz",
        ])
        self.preset_combo.currentTextChanged.connect(self.apply_preset)

        layout.addRow("Preset", self.preset_combo)
        layout.addRow("Start [Hz]", self.f_start)
        layout.addRow("Stop [Hz]", self.f_stop)
        layout.addRow("Puncte / decadă", self.points_dec)
        layout.addRow("Repetări", self.repeats)
        layout.addRow("Generator Vpp", self.amplitude)
        layout.addRow("Offset [V]", self.offset)
        layout.addRow("Screen cycles", self.screen_cycles)
        layout.addRow("Settle [s]", self.settle)
        layout.addRow("CH scale inițial", self.ch_scale)
        layout.addRow("Cuplaj", self.coupling)
        layout.addRow("", self.autoscale)

        self.start_btn = QtWidgets.QPushButton("Start")
        self.stop_btn = QtWidgets.QPushButton("Stop")
        self.stop_btn.setEnabled(False)

        self.clear_btn = QtWidgets.QPushButton("Clear")
        self.save_png_btn = QtWidgets.QPushButton("Save PNG")
        self.open_folder_btn = QtWidgets.QPushButton("Open Folder")
        self.save_settings_btn = QtWidgets.QPushButton("Save Settings")
        self.load_settings_btn = QtWidgets.QPushButton("Load Settings")

        self.start_btn.clicked.connect(self.start_sweep)
        self.stop_btn.clicked.connect(self.stop_sweep)
        self.clear_btn.clicked.connect(self.clear_plot_safe)
        self.save_png_btn.clicked.connect(self.save_png_manual)
        self.open_folder_btn.clicked.connect(self.open_output_folder)
        self.save_settings_btn.clicked.connect(self.save_settings)
        self.load_settings_btn.clicked.connect(self.load_settings)

        layout.addRow(self.start_btn, self.stop_btn)
        layout.addRow(self.clear_btn, self.save_png_btn)
        layout.addRow(self.open_folder_btn)
        layout.addRow(self.save_settings_btn, self.load_settings_btn)

        self.info = QtWidgets.QTextEdit()
        self.info.setReadOnly(True)
        self.info.setMinimumHeight(250)
        layout.addRow("Log", self.info)

        return box

    def clear_plot_safe(self):
        if hasattr(self, "canvas"):
            self.canvas.clear_plot()
        if hasattr(self, "table"):
            self.table.setRowCount(0)
        self.last_rows = []

    def set_combo_text_safe(self, combo, value):
        idx = combo.findText(value)
        if idx >= 0:
            combo.setCurrentIndex(idx)

    def apply_preset(self, name):
        if name == "Custom":
            return

        # Blocăm temporar semnalele ca să nu apară apeluri inutile.
        self.preset_combo.blockSignals(True)

        if name == "RC / Audio 10 Hz - 100 kHz":
            self.f_start.setValue(10.0)
            self.f_stop.setValue(100000.0)
            self.points_dec.setValue(10)
            self.repeats.setValue(1)
            self.amplitude.setValue(1.0)
            self.offset.setValue(0.0)
            self.screen_cycles.setValue(1.5)
            self.settle.setValue(1.2)
            self.autoscale.setChecked(True)
            self.set_combo_text_safe(self.ch_scale, "200mV")
            self.set_combo_text_safe(self.coupling, "AC")

        elif name == "Audio 20 Hz - 20 kHz":
            self.f_start.setValue(20.0)
            self.f_stop.setValue(20000.0)
            self.points_dec.setValue(12)
            self.repeats.setValue(1)
            self.amplitude.setValue(1.0)
            self.offset.setValue(0.0)
            self.screen_cycles.setValue(1.5)
            self.settle.setValue(1.0)
            self.autoscale.setChecked(True)
            self.set_combo_text_safe(self.ch_scale, "200mV")
            self.set_combo_text_safe(self.coupling, "AC")

        elif name == "SMPS Loop 10 Hz - 100 kHz":
            self.f_start.setValue(10.0)
            self.f_stop.setValue(100000.0)
            self.points_dec.setValue(10)
            self.repeats.setValue(2)
            self.amplitude.setValue(0.05)
            self.offset.setValue(0.0)
            self.screen_cycles.setValue(2.0)
            self.settle.setValue(1.5)
            self.autoscale.setChecked(True)
            self.set_combo_text_safe(self.ch_scale, "20mV")
            self.set_combo_text_safe(self.coupling, "AC")

        elif name == "Fast Check 100 Hz - 10 kHz":
            self.f_start.setValue(100.0)
            self.f_stop.setValue(10000.0)
            self.points_dec.setValue(5)
            self.repeats.setValue(1)
            self.amplitude.setValue(1.0)
            self.offset.setValue(0.0)
            self.screen_cycles.setValue(1.5)
            self.settle.setValue(0.8)
            self.autoscale.setChecked(True)
            self.set_combo_text_safe(self.ch_scale, "200mV")
            self.set_combo_text_safe(self.coupling, "AC")

        self.preset_combo.blockSignals(False)
        self.append_log(f"Preset aplicat: {name}")

    def collect_params(self):
        return {
            "preset": self.preset_combo.currentText() if hasattr(self, "preset_combo") else "Custom",
            "f_start": float(self.f_start.value()),
            "f_stop": float(self.f_stop.value()),
            "points_per_decade": int(self.points_dec.value()),
            "repeats": int(self.repeats.value()),
            "amplitude": float(self.amplitude.value()),
            "offset": float(self.offset.value()),
            "screen_cycles": float(self.screen_cycles.value()),
            "settle_s": float(self.settle.value()),
            "autoscale": bool(self.autoscale.isChecked()),
            "autoscale_min_counts": 1800,
            "autoscale_max_counts": 9500,
            "ch_scale": self.ch_scale.currentText(),
            "coupling": self.coupling.currentText(),
        }

    def append_log(self, text):
        self.info.append(text)
        self.status_label.setText(text)

    def start_sweep(self):
        if self.worker is not None and self.worker.isRunning():
            return

        self.canvas.clear_plot()
        if hasattr(self, "table"):
            self.table.setRowCount(0)
        self.info.clear()
        self.last_csv = ""
        self.last_png = ""
        self.last_rows = []
        self.last_rows = []

        params = self.collect_params()

        self.worker = SweepWorker(params)
        self.worker.point_ready.connect(self.on_point_ready)
        self.worker.status.connect(self.append_log)
        self.worker.finished_ok.connect(self.on_finished)
        self.worker.failed.connect(self.on_failed)

        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)

        self.append_log("Pornesc măsurarea...")
        self.worker.start()

    def stop_sweep(self):
        if self.worker is not None:
            self.append_log("Cer oprire...")
            self.worker.request_stop()

    def append_table_row(self, row):
        if not hasattr(self, "table"):
            return

        r = self.table.rowCount()
        self.table.insertRow(r)

        def fmt(value, pattern):
            if value is None:
                return ""
            try:
                return pattern.format(float(value))
            except Exception:
                return str(value)

        values = [
            fmt(row.get("freq_hz"), "{:.3f}"),
            fmt(row.get("gain_db"), "{:.3f}"),
            fmt(row.get("phase_deg"), "{:.3f}"),
            str(row.get("ch1_scale", "")),
            str(row.get("ch2_scale", "")),
            str(row.get("timebase", "")),
        ]

        for c, value in enumerate(values):
            item = QtWidgets.QTableWidgetItem(value)
            if c in (0, 1, 2):
                item.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
            else:
                item.setTextAlignment(QtCore.Qt.AlignCenter)
            self.table.setItem(r, c, item)

        self.table.scrollToBottom()

    def on_point_ready(self, row):
        self.canvas.add_point(row)
        self.append_table_row(row)
        self.last_rows.append(dict(row))

    def on_finished(self, csv_name, png_name):
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)

        self.last_csv = csv_name

        if csv_name:
            png_name = csv_name.replace(".csv", ".png")
            self.canvas.save_png(png_name)
            self.last_png = png_name
            self.update_file_paths_display()
            self.append_log("========================================")
            self.append_log(f"CSV salvat: {os.path.abspath(csv_name)}")
            self.append_log(f"PNG salvat: {os.path.abspath(png_name)}")
            self.append_log("========================================")
        else:
            self.append_log("Nu s-au salvat date.")

        self.append_log("Măsurare terminată.")

    def on_failed(self, msg):
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.append_log(f"EROARE: {msg}")

    def save_settings(self):
        data = self.collect_params()
        filename, _ = QtWidgets.QFileDialog.getSaveFileName(
            self,
            "Salvează setările",
            os.path.join(APP_SETTINGS_DIR, "bode_settings.json"),
            "JSON files (*.json)"
        )

        if not filename:
            return

        try:
            with open(filename, "w", encoding="utf-8") as fp:
                json.dump(data, fp, indent=4)
            self.append_log(f"Setări salvate: {filename}")
        except Exception as e:
            self.append_log(f"Eroare la salvarea setărilor: {e}")

    def load_settings(self):
        filename, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            "Încarcă setările",
            APP_SETTINGS_DIR,
            "JSON files (*.json)"
        )

        if not filename:
            return

        try:
            with open(filename, "r", encoding="utf-8") as fp:
                data = json.load(fp)

            preset_value = str(data.get("preset", "Custom"))
            if hasattr(self, "preset_combo"):
                idx = self.preset_combo.findText(preset_value)
                self.preset_combo.blockSignals(True)
                if idx >= 0:
                    self.preset_combo.setCurrentIndex(idx)
                else:
                    self.preset_combo.setCurrentText("Custom")
                self.preset_combo.blockSignals(False)

            self.f_start.setValue(float(data.get("f_start", self.f_start.value())))
            self.f_stop.setValue(float(data.get("f_stop", self.f_stop.value())))
            self.points_dec.setValue(int(data.get("points_per_decade", self.points_dec.value())))
            self.repeats.setValue(int(data.get("repeats", self.repeats.value())))
            self.amplitude.setValue(float(data.get("amplitude", self.amplitude.value())))
            self.offset.setValue(float(data.get("offset", self.offset.value())))
            self.screen_cycles.setValue(float(data.get("screen_cycles", self.screen_cycles.value())))
            self.settle.setValue(float(data.get("settle_s", self.settle.value())))

            autoscale_value = bool(data.get("autoscale", self.autoscale.isChecked()))
            self.autoscale.setChecked(autoscale_value)

            ch_scale_value = str(data.get("ch_scale", self.ch_scale.currentText()))
            idx = self.ch_scale.findText(ch_scale_value)
            if idx >= 0:
                self.ch_scale.setCurrentIndex(idx)

            coupling_value = str(data.get("coupling", self.coupling.currentText()))
            idx = self.coupling.findText(coupling_value)
            if idx >= 0:
                self.coupling.setCurrentIndex(idx)

            self.append_log(f"Setări încărcate: {filename}")

        except Exception as e:
            self.append_log(f"Eroare la încărcarea setărilor: {e}")

    def clear_file_paths(self):
        self.last_csv = ""
        self.last_png = ""
        self.last_rows = []
        if hasattr(self, "csv_path_edit"):
            self.csv_path_edit.clear()
        if hasattr(self, "png_path_edit"):
            self.png_path_edit.clear()
        self.append_log("Căile fișierelor au fost șterse din afișaj.")

    def update_file_paths_display(self):
        if hasattr(self, "csv_path_edit"):
            self.csv_path_edit.setText(os.path.abspath(self.last_csv) if self.last_csv else "")
        if hasattr(self, "png_path_edit"):
            self.png_path_edit.setText(os.path.abspath(self.last_png) if self.last_png else "")

    def test_connection(self):
        dev = None
        try:
            dev = open_scope_usb()
            idn = query_text(dev, "*IDN?", delay=0.5)
            if hasattr(self, "instrument_idn_edit"):
                self.instrument_idn_edit.setText(idn)
            self.append_log(f"Conexiune OK: {idn}")
        except Exception as e:
            self.append_log(f"Eroare conexiune instrument: {e}")
        finally:
            if dev is not None:
                close_scope_usb(dev)

    def send_simple_scope_command(self, cmd):
        dev = None
        try:
            dev = open_scope_usb()
            write_cmd(dev, cmd, delay=0.3)
            self.append_log(f"Trimis: {cmd}")
        except Exception as e:
            self.append_log(f"Eroare la comanda {cmd}: {e}")
        finally:
            if dev is not None:
                close_scope_usb(dev)

    def open_output_folder(self):
        folder = APP_SAVED_DIR
        try:
            subprocess.Popen(["xdg-open", folder])
            self.append_log(f"Folder deschis: {folder}")
        except Exception as e:
            self.append_log(f"Nu pot deschide folderul: {e}")

    def export_html_report(self):
        if not self.last_rows:
            QtWidgets.QMessageBox.warning(
                self,
                "Export Report",
                "Nu există date de exportat. Rulează întâi o măsurare."
            )
            return

        default_name = os.path.join(
            APP_SAVED_DIR,
            "bode_report_" + datetime.now().strftime("%Y%m%d_%H%M%S") + ".html"
        )

        filename, _ = QtWidgets.QFileDialog.getSaveFileName(
            self,
            "Salvează raport HTML",
            default_name,
            "HTML files (*.html)"
        )

        if not filename:
            return

        if not filename.lower().endswith(".html"):
            filename += ".html"

        # Salvăm graficul lângă raport
        base = os.path.splitext(filename)[0]
        report_png = base + "_plot.png"
        self.canvas.save_png(report_png)

        mode = self.mode_combo.currentText() if hasattr(self, "mode_combo") else ""
        preset = self.preset_combo.currentText() if hasattr(self, "preset_combo") else ""

        params = self.collect_params()

        rows_html = []
        for row in self.last_rows:
            rows_html.append(
                "<tr>"
                f"<td>{float(row.get('freq_hz', 0.0)):.3f}</td>"
                f"<td>{float(row.get('gain_db', 0.0)):.3f}</td>"
                f"<td>{float(row.get('phase_deg', 0.0)):.3f}</td>"
                f"<td>{html.escape(str(row.get('ch1_scale', '')))}</td>"
                f"<td>{html.escape(str(row.get('ch2_scale', '')))}</td>"
                f"<td>{html.escape(str(row.get('timebase', '')))}</td>"
                "</tr>"
            )

        params_html = []
        for k in sorted(params.keys()):
            params_html.append(
                f"<tr><td>{html.escape(str(k))}</td><td>{html.escape(str(params[k]))}</td></tr>"
            )

        csv_abs = os.path.abspath(self.last_csv) if self.last_csv else ""
        png_abs = os.path.abspath(self.last_png) if self.last_png else ""
        report_png_name = os.path.basename(report_png)

        content = f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<title>Bode / FRA Report</title>
<style>
body {{
    font-family: Arial, sans-serif;
    margin: 32px;
    color: #202020;
}}
h1 {{
    margin-bottom: 4px;
}}
.subtitle {{
    color: #555;
    margin-bottom: 24px;
}}
.section {{
    margin-top: 28px;
}}
table {{
    border-collapse: collapse;
    width: 100%;
    margin-top: 10px;
    font-size: 13px;
}}
th, td {{
    border: 1px solid #bbb;
    padding: 6px 8px;
}}
th {{
    background: #eaeaea;
}}
td {{
    text-align: right;
}}
td.left {{
    text-align: left;
}}
img {{
    max-width: 100%;
    border: 1px solid #ccc;
    margin-top: 10px;
}}
.warning {{
    background: #fff3cd;
    border: 1px solid #e0c36a;
    padding: 12px;
    margin-top: 16px;
}}
.footer {{
    margin-top: 30px;
    font-size: 12px;
    color: #666;
}}
@media print {{
    body {{
        margin: 16mm;
    }}
}}
</style>
</head>
<body>

<h1>Bode / FRA Measurement Report</h1>
<div class="subtitle">
Generated: {html.escape(datetime.now().strftime("%Y-%m-%d %H:%M:%S"))}<br>
Instrument: Multicomp Pro MP720106 / USB Deep Memory 100K
</div>

<div class="section">
<h2>Measurement Summary</h2>
<table>
<tr><th class="left">Field</th><th class="left">Value</th></tr>
<tr><td class="left">Mode</td><td class="left">{html.escape(mode)}</td></tr>
<tr><td class="left">Preset</td><td class="left">{html.escape(preset)}</td></tr>
<tr><td class="left">CSV file</td><td class="left">{html.escape(csv_abs)}</td></tr>
<tr><td class="left">PNG file</td><td class="left">{html.escape(png_abs)}</td></tr>
</table>
</div>

"""

        if mode == "SMPS Loop":
            content += """
<div class="warning">
<b>SMPS Loop warning:</b><br>
Use proper injection transformer, small signal level and correct isolation.
Do not connect oscilloscope ground to dangerous primary-side nodes.
</div>
"""

        content += f"""
<div class="section">
<h2>Measurement Settings</h2>
<table>
<tr><th class="left">Parameter</th><th class="left">Value</th></tr>
{''.join(params_html)}
</table>
</div>

<div class="section">
<h2>Gain / Phase Plot</h2>
<img src="{html.escape(report_png_name)}" alt="Bode plot">
</div>

<div class="section">
<h2>Measurement Points</h2>
<table>
<tr>
<th>Freq [Hz]</th>
<th>Gain [dB]</th>
<th>Phase [deg]</th>
<th>CH1</th>
<th>CH2</th>
<th>Timebase</th>
</tr>
{''.join(rows_html)}
</table>
</div>

<div class="footer">
Generated by bode_usb_deepmem_gui_v7_report.py
</div>

</body>
</html>
"""

        with open(filename, "w", encoding="utf-8") as fp:
            fp.write(content)

        self.append_log(f"Raport HTML salvat: {os.path.abspath(filename)}")
        self.append_log(f"Grafic raport salvat: {os.path.abspath(report_png)}")

        try:
            subprocess.Popen(["xdg-open", APP_SAVED_DIR])
        except Exception as e:
            self.append_log(f"Nu pot deschide folderul raportului: {e}")

    def save_png_manual(self):
        filename, _ = QtWidgets.QFileDialog.getSaveFileName(
            self,
            "Salvează PNG",
            os.path.join(APP_SAVED_DIR, "bode_plot.png"),
            "PNG files (*.png)"
        )
        if filename:
            self.canvas.save_png(filename)
            self.last_png = filename
            self.update_file_paths_display()
            self.append_log(f"PNG salvat: {filename}")


def main():
    app = QtWidgets.QApplication(sys.argv)
    win = MainWindow()
    win.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
