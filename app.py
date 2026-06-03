import serial
import serial.tools.list_ports
from flask import Flask, render_template, jsonify
import threading
import time

app = Flask(__name__)

# ── Port config — None = auto-detect ─────────────────────────
SERIAL_PORT = None
BAUD_RATE   = 115200

def find_port():
    ports = serial.tools.list_ports.comports()
    for p in ports:
        desc = p.description.upper()
        if any(x in desc for x in ['CP210', 'CH340', 'USB', 'UART', 'SILICON', 'SERIAL']):
            print(f"Auto-detected ESP32 on {p.device} ({p.description})")
            return p.device
    if ports:
        print(f"Fallback to first port: {ports[0].device}")
        return ports[0].device
    return None

# ── Shared state ──────────────────────────────────────────────
state = {
    "status":        "IDLE",
    "rms":           0.0,
    "spikes":        0,
    "fault_prob":    0.0,
    "temperature":   None,
    "current_draw":  None,
    "history":       [],
    "connected":     False,
    "fault_count":   0,
    "normal_count":  0,
    "total_count":   0,
    "last_line":     "",
    "port":          "",
    "rms_history":   [],
    "spike_history": [],
    "prob_history":  [],
    "temp_history":  [],
    "curr_history":  [],
    "timestamps":    [],
}

def read_esp32():
    port = SERIAL_PORT or find_port()
    if not port:
        print("No serial port found. Running in demo mode.")
        return

    state["port"] = port
    try:
        ser = serial.Serial(port, BAUD_RATE, timeout=1)
        state["connected"] = True
        print(f"Connected on {port} at {BAUD_RATE} baud")
    except Exception as e:
        print(f"Cannot open {port}: {e}")
        return

    while True:
        try:
            raw  = ser.readline()
            line = raw.decode('utf-8', errors='ignore').strip()
            if not line:
                continue

            state["last_line"] = line

            # Skip non-CSV lines
            if line[0].isalpha() and ',' not in line:
                continue
            if line.startswith('[') or line.startswith('-'):
                continue

            parts = line.split(',')
            if len(parts) < 4:
                continue

            try:
                rms        = float(parts[0])
                spikes     = int(float(parts[1]))
                fault_prob = float(parts[2])
                label      = parts[3].strip().upper()

                if label not in ["NORMAL", "FAULT", "IDLE"]:
                    continue

                # Optional extra sensors
                temperature  = float(parts[4]) if len(parts) > 4 else None
                current_draw = float(parts[5]) if len(parts) > 5 else None

                ts = time.strftime("%H:%M:%S")

                state["rms"]          = rms
                state["spikes"]       = spikes
                state["fault_prob"]   = fault_prob
                state["status"]       = label
                state["temperature"]  = temperature
                state["current_draw"] = current_draw
                state["total_count"] += 1

                if label == "FAULT":
                    state["fault_count"] += 1
                elif label == "NORMAL":
                    state["normal_count"] += 1

                # Rolling 60-point history for graphs
                for lst, val in [
                    ("rms_history",   rms),
                    ("spike_history", spikes),
                    ("prob_history",  round(fault_prob * 100, 1)),
                    ("temp_history",  temperature if temperature is not None else None),
                    ("curr_history",  current_draw if current_draw is not None else None),
                    ("timestamps",    ts),
                ]:
                    state[lst].append(val)
                    if len(state[lst]) > 60:
                        state[lst].pop(0)

                state["history"].append({
                    "time":       ts,
                    "rms":        round(rms, 1),
                    "spikes":     spikes,
                    "fault_prob": round(fault_prob * 100, 1),
                    "temperature": round(temperature, 1) if temperature is not None else None,
                    "current":    round(current_draw, 3) if current_draw is not None else None,
                    "status":     label,
                })
                if len(state["history"]) > 30:
                    state["history"].pop(0)

            except ValueError:
                continue

        except Exception as e:
            print(f"Read error: {e}")
            time.sleep(0.1)

import random, math

def demo_mode():
    t = 0
    while True:
        t += 0.1
        base_rms = 280 + 40 * math.sin(t)
        fault = (t % 30) > 22  # fault for 8 seconds every 30 seconds
        if fault:
            rms = base_rms + random.uniform(150, 250)
        else:
            rms = base_rms + random.uniform(-20, 20)

        spikes     = int((rms / 500) * 100)
        fault_prob = min(0.99, max(0.01, (spikes - 52) / 50))
        label      = 'FAULT' if spikes > 69 else 'NORMAL' if spikes >= 52 else 'IDLE'
        ts         = time.strftime("%H:%M:%S")

        state["rms"]          = round(rms, 1)
        state["spikes"]       = spikes
        state["fault_prob"]   = round(fault_prob, 3)
        state["status"]       = label
        state["connected"]    = True
        state["port"]         = "DEMO MODE"
        state["total_count"] += 1
        if label == "FAULT":   state["fault_count"]  += 1
        elif label == "NORMAL": state["normal_count"] += 1

        for lst, val in [
            ("rms_history",   round(rms,1)),
            ("spike_history", spikes),
            ("prob_history",  round(fault_prob*100,1)),
            ("timestamps",    ts),
        ]:
            state[lst].append(val)
            if len(state[lst]) > 60: state[lst].pop(0)

        state["history"].append({
            "time": ts, "rms": round(rms,1), "spikes": spikes,
            "fault_prob": round(fault_prob*100,1),
            "temperature": None, "current": None, "status": label
        })
        if len(state["history"]) > 30: state["history"].pop(0)

        time.sleep(0.5)

port = find_port()
if port:
    threading.Thread(target=read_esp32, daemon=True).start()
else:
    print("No ESP32 found — running in DEMO MODE")
    threading.Thread(target=demo_mode, daemon=True).start()

@app.route('/')
def dashboard():
    return render_template('index.html')

@app.route('/data')
def data():
    keys = [
        "rms", "spikes", "fault_prob", "status", "history",
        "rms_history", "spike_history", "prob_history", "timestamps",
        "connected", "total_count", "fault_count", "normal_count", "port",
        "temperature", "current_draw"
    ]
    return jsonify({k: state[k] for k in keys})

if __name__ == '__main__':
    print("=" * 44)
    print("  SpikeSense Dashboard  ->  http://localhost:5000")
    print("=" * 44)
    app.run(debug=False, port=5000)