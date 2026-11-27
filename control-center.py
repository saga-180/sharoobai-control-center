#!/usr/bin/env python3
# OpenCode Control Center for Termux
# English-only terminal UI; no third-party Python packages required.

import os
import sys
import json
import time
import signal
import socket
import secrets
import getpass
import subprocess
import urllib.request
import urllib.error
from pathlib import Path
from datetime import datetime

HOME = Path.home()
PROJECT = HOME / "OpenCode-Project"
ROTATOR_DIR = PROJECT / "groq-rotator"
ROTATOR = ROTATOR_DIR / "groq_rotator.py"
KEYS_FILE = ROTATOR_DIR / "keys.json"
STATE_FILE = ROTATOR_DIR / "state.json"
LOG_FILE = ROTATOR_DIR / "rotator.log"
CONTROL_DIR = PROJECT / ".sharoobai"
PID_DIR = CONTROL_DIR / "pids"
WEB_PORT = 28571
WEB_HOST = "127.0.0.1"
WEB_URL = f"http://{WEB_HOST}:{WEB_PORT}"
OPENCODE_CONFIG = HOME / ".config" / "opencode" / "opencode.json"
SERVICE_CONFIG = HOME / ".config" / "opencode" / "service.json"

for folder in (CONTROL_DIR, PID_DIR):
    folder.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(folder, 0o700)
    except OSError:
        pass

RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"
CYAN = "\033[96m"
BLUE = "\033[94m"
GREEN = "\033[92m"
YELLOW = "\033[93m"
RED = "\033[91m"
WHITE = "\033[97m"
MAGENTA = "\033[95m"

def term_clear():
    os.system("clear")

def pause(message="Press Enter to return to the menu..."):
    try:
        input(f"\n{DIM}{message}{RESET}")
    except (EOFError, KeyboardInterrupt):
        pass

def line(char="─", width=None):
    width = width or min(max(os.get_terminal_size().columns - 2, 32), 76)
    return char * width

def safe_read_json(path, default):
    try:
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default

def write_json_secure(path, data):
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    os.chmod(tmp, 0o600)
    tmp.replace(path)

def http_status(url, timeout=1.5):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "SharoobAI-Control-Center"})
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return response.status, response.read(4096)
    except urllib.error.HTTPError as exc:
        return exc.code, b""
    except Exception:
        return None, b""

def rotator_health():
    status, body = http_status("http://127.0.0.1:28572/health")
    if status == 200:
        try:
            return json.loads(body.decode("utf-8", "replace"))
        except Exception:
            return {"status": "ok"}
    return None

def get_opencode_bin():
    from shutil import which
    return which("opencode")

def proc_cmdline(pid):
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
        return raw.replace(b"\0", b" ").decode("utf-8", "replace").strip()
    except Exception:
        return ""

def all_processes():
    result = []
    proc = Path("/proc")
    try:
        entries = list(proc.iterdir())
    except Exception:
        return result
    for entry in entries:
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        cmd = proc_cmdline(pid)
        if cmd:
            result.append((pid, cmd))
    return result

def find_rotator_pids():
    expected = str(ROTATOR)
    found = []
    for pid, cmd in all_processes():
        if "python" in cmd and expected in cmd and pid != os.getpid():
            found.append(pid)
    return found

def find_web_pids():
    found = []
    for pid, cmd in all_processes():
        if pid == os.getpid():
            continue
        if "opencode" in cmd and "serve" in cmd and f"--port {WEB_PORT}" in cmd:
            found.append(pid)
    return found

def pidfile(name):
    return PID_DIR / f"{name}.pid"

def save_pid(name, pid):
    pidfile(name).write_text(str(pid), encoding="ascii")
    os.chmod(pidfile(name), 0o600)

def read_pid(name):
    try:
        return int(pidfile(name).read_text().strip())
    except Exception:
        return None

def remove_pid(name):
    try:
        pidfile(name).unlink()
    except FileNotFoundError:
        pass
    except Exception:
        pass

def spawn_background(name, args, cwd, log_path, env=None):
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_handle = open(log_path, "ab", buffering=0)
    proc = subprocess.Popen(
        args,
        cwd=str(cwd),
        stdin=subprocess.DEVNULL,
        stdout=log_handle,
        stderr=subprocess.STDOUT,
        env=env,
        start_new_session=True,
        close_fds=True,
    )
    log_handle.close()
    save_pid(name, proc.pid)
    return proc.pid

def wait_for_health(check, seconds=12):
    deadline = time.time() + seconds
    while time.time() < deadline:
        result = check()
        if result:
            return result
        time.sleep(0.4)
    return None

def start_rotator():
    term_clear()
    print_header()
    health = rotator_health()
    if health:
        keys = health.get("configured_keys", "?")
        available = health.get("available_keys", "?")
        print(f"{GREEN}● Groq Rotator is already running{RESET}")
        print(f"  Configured keys: {keys}    Available keys: {available}")
        pids = find_rotator_pids()
        if pids:
            save_pid("rotator", pids[0])
        pause()
        return

    if not ROTATOR.exists():
        print(f"{RED}Rotator script not found:{RESET} {ROTATOR}")
        pause()
        return

    try:
        pid = spawn_background(
            "rotator",
            [sys.executable, str(ROTATOR)],
            ROTATOR_DIR,
            CONTROL_DIR / "rotator-console.log",
        )
    except Exception as exc:
        print(f"{RED}Could not start Groq Rotator: {type(exc).__name__}: {exc}{RESET}")
        pause()
        return

    health = wait_for_health(rotator_health, 12)
    if health:
        print(f"{GREEN}● Groq Rotator started in the background{RESET}")
        print(f"  PID: {pid}")
        print(f"  Configured keys: {health.get('configured_keys', '?')}")
        print(f"  Available keys: {health.get('available_keys', '?')}")
        print("  The control panel remains active.")
    else:
        print(f"{RED}Rotator did not become healthy.{RESET}")
        print(f"  Check: {LOG_FILE}")
        print(f"  Console log: {CONTROL_DIR / 'rotator-console.log'}")
    pause()

def load_web_password():
    data = safe_read_json(SERVICE_CONFIG, {})
    password = data.get("password") if isinstance(data, dict) else None
    if isinstance(password, str) and password:
        return password
    stored = CONTROL_DIR / "web-password"
    try:
        password = stored.read_text(encoding="utf-8").strip()
        if password:
            return password
    except Exception:
        pass
    password = secrets.token_urlsafe(24)
    stored.write_text(password + "\n", encoding="utf-8")
    os.chmod(stored, 0o600)
    return password

def get_service_url():
    opencode = get_opencode_bin()
    if not opencode:
        return None
    try:
        result = subprocess.run(
            [opencode, "service", "status"],
            cwd=str(PROJECT),
            capture_output=True,
            text=True,
            timeout=15,
        )
        output = (result.stdout or "") + "\\n" + (result.stderr or "")
        for line in output.splitlines():
            for token in line.split():
                token = token.strip().rstrip(".,;)")
                if token.startswith(("http://", "https://")):
                    return token
    except Exception:
        pass
    return None


def create_pairing_link(base_url=None):
    opencode = get_opencode_bin()
    if not opencode:
        return None, "OpenCode executable was not found."
    try:
        result = subprocess.run(
            [opencode, "pair", "--url", base_url or WEB_URL],
            cwd=str(PROJECT),
            capture_output=True,
            text=True,
            timeout=20,
        )
        output = (result.stdout or "") + "\\n" + (result.stderr or "")
        if result.returncode != 0:
            return None, output.strip() or "Pairing command failed."
        for line in output.splitlines():
            for item in line.split():
                if item.startswith(("http://", "https://")):
                    return item.strip(), None
        return None, "No pairing URL was returned."
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"


def start_web():
    global WEB_URL
    term_clear()
    print_header()
    opencode = get_opencode_bin()
    if not opencode:
        print(f"{RED}OpenCode executable was not found in PATH.{RESET}")
        pause()
        return

    service_url = get_service_url()
    if not service_url:
        print(f"{YELLOW}Starting OpenCode service...{RESET}")
        try:
            subprocess.run(
                [opencode, "service", "start"],
                cwd=str(PROJECT),
                capture_output=True,
                text=True,
                timeout=30,
            )
        except Exception as exc:
            print(f"{RED}Could not start service: {exc}{RESET}")
            pause()
            return
        for _ in range(15):
            time.sleep(1)
            service_url = get_service_url()
            if service_url:
                break

    if not service_url:
        print(f"{RED}Could not detect OpenCode service URL.{RESET}")
        pause()
        return

    WEB_URL = service_url
    print(f"{GREEN}OpenCode service detected: {WEB_URL}{RESET}")
    pairing_link, pairing_error = create_pairing_link(WEB_URL)
    show_web_details(
        None, "Official OpenCode background service",
        pairing_link, pairing_error
    )


def show_web_details(password, note, pairing_link=None, pairing_error=None):
    while True:
        term_clear()
        print_header()
        print(f"\\n{CYAN}WEB ACCESS{RESET}")
        print(f"  URL:      {BOLD}{WEB_URL}{RESET}")
        if password:
            print("  Username: opencode")
            print(f"  Password: {password}")
        else:
            print("  Authentication: OpenCode device pairing")
        print(f"  Status:   {GREEN}RUNNING{RESET}")
        print(f"  Info:     {note}")

        print(f"\\n{CYAN}DEVICE PAIRING{RESET}")
        if pairing_link:
            print(f"  Pairing Link: {BOLD}{pairing_link}{RESET}")
            print("  Expires in 5 minutes and works once.")
            print("  Paste the full pairing link in the browser/app.")
        else:
            print(f"  {YELLOW}Could not generate pairing link: {pairing_error}{RESET}")

        print("\\n  [R] Generate a NEW pairing link")
        print("  [O] Open pairing link in Android Chrome")
        print("  [Enter] Return to control panel")

        try:
            choice = input("  > ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            return

        if choice == "r":
            print(f"\\n{CYAN}Generating a new one-time pairing link...{RESET}")
            pairing_link, pairing_error = create_pairing_link()
            continue

        if choice == "o":
            target = pairing_link or WEB_URL
            try:
                subprocess.Popen(
                    ["am", "start", "-a", "android.intent.action.VIEW", "-d", target],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                print(f"{GREEN}Browser launch requested.{RESET}")
                time.sleep(1)
            except Exception as exc:
                print(f"{YELLOW}Could not open Chrome: {exc}{RESET}")
                print(f"Open manually: {target}")
            continue

        return


def launch_tui():
    term_clear()
    print_header()
    opencode = get_opencode_bin()
    if not opencode:
        print(f"{RED}OpenCode executable was not found in PATH.{RESET}")
        pause()
        return

    print(f"{GREEN}Launching OpenCode TUI in standalone mode...{RESET}")
    print(f"{DIM}The control panel will return after you exit OpenCode.{RESET}\n")
    try:
        proc = subprocess.Popen(
            [opencode, "--standalone"],
            cwd=str(PROJECT),
            start_new_session=False,
        )
        save_pid("tui", proc.pid)
        proc.wait()
    except KeyboardInterrupt:
        print("\nOpenCode TUI interrupted.")
    except Exception as exc:
        print(f"{RED}Could not launch OpenCode TUI: {type(exc).__name__}: {exc}{RESET}")
    finally:
        remove_pid("tui")
    pause("Press Enter to return to the control panel...")

def add_key():
    term_clear()
    print_header()
    keys_data = safe_read_json(KEYS_FILE, {"keys": []})
    items = keys_data.get("keys", []) if isinstance(keys_data, dict) else []
    if not isinstance(items, list):
        items = []
    print(f"{CYAN}ADD A GROQ API KEY{RESET}")
    print("The key is entered invisibly and saved locally with file permissions 600.")
    print("It will never be printed in the dashboard or logs.\n")
    try:
        key_id = input("Account label (example: groq-account-5): ").strip()
        if not key_id:
            print(f"{YELLOW}Cancelled: account label is required.{RESET}")
            pause()
            return
        if any(str(x.get("id", "")) == key_id for x in items if isinstance(x, dict)):
            print(f"{YELLOW}That account label already exists.{RESET}")
            pause()
            return
        key = getpass.getpass("Groq API key (hidden): ").strip()
        if not key:
            print(f"{YELLOW}Cancelled: empty key.{RESET}")
            pause()
            return
        if any(isinstance(x, dict) and x.get("key") == key for x in items):
            print(f"{YELLOW}This key is already registered under another label.{RESET}")
            pause()
            return
        items.append({"id": key_id, "key": key})
        write_json_secure(KEYS_FILE, {"keys": items})
        print(f"\n{GREEN}Key added successfully: {key_id}{RESET}")
        print(f"Total configured keys: {len(items)}")
        print("The rotator reads the key list on incoming requests; restart is not normally required.")
    except KeyboardInterrupt:
        print("\nCancelled.")
    pause()

def fmt_time(ts):
    try:
        return datetime.fromtimestamp(float(ts)).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return "unknown"

def read_log_lines(limit=120):
    try:
        with LOG_FILE.open("r", encoding="utf-8", errors="replace") as f:
            return f.readlines()[-limit:]
    except Exception:
        return []

def key_statuses():
    keys_data = safe_read_json(KEYS_FILE, {"keys": []})
    keys = keys_data.get("keys", []) if isinstance(keys_data, dict) else []
    state = safe_read_json(STATE_FILE, {})
    lines = read_log_lines(1000)
    now = time.time()
    results = []
    for item in keys:
        if not isinstance(item, dict):
            continue
        kid = str(item.get("id", ""))
        entry = state.get(kid, {}) if isinstance(state, dict) else {}
        until = entry.get("until", 0) if isinstance(entry, dict) else 0
        reason = entry.get("reason", "") if isinstance(entry, dict) else ""
        last_event = None
        for ln in reversed(lines):
            if f"key={kid} " in ln or f"key={kid} attempts=" in ln:
                last_event = ln.strip()
                break
        if isinstance(until, (int, float)) and until > now:
            remaining = int(until - now)
            if reason == "rate_limit":
                status = f"RATE LIMITED ({remaining}s)"
            elif reason == "auth_or_permission":
                status = f"AUTH / PERMISSION HOLD ({remaining}s)"
            else:
                status = f"COOLDOWN ({remaining}s)"
        elif reason and isinstance(until, (int, float)) and until:
            status = "READY (cooldown expired)"
        elif last_event and "rate limit" in last_event.lower():
            status = "CHECK STATE"
        elif last_event and "auth/permission" in last_event.lower():
            status = "CHECK STATE"
        elif last_event and "request succeeded" in last_event.lower():
            status = "WORKING"
        else:
            status = "READY / NOT YET USED"
        results.append((kid, status, last_event or "No request recorded"))
    return results

def show_logs():
    term_clear()
    print_header()
    health = rotator_health()
    print(f"{CYAN}KEY STATUS{RESET}")
    if health:
        print(f"Rotator: {GREEN}ONLINE{RESET} | Configured: {health.get('configured_keys', '?')} | Available: {health.get('available_keys', '?')}")
    else:
        print(f"Rotator: {RED}OFFLINE{RESET}")
    print(line())
    statuses = key_statuses()
    if not statuses:
        print("No keys are configured.")
    for kid, status, last_event in statuses:
        color = GREEN if status.startswith(("WORKING", "READY")) else YELLOW
        print(f"{BOLD}{kid}{RESET}")
        print(f"  Status: {color}{status}{RESET}")
        print(f"  Last event: {last_event[-150:]}")
    print("\n" + line())
    print(f"{CYAN}RECENT ROTATOR LOG{RESET}")
    lines = read_log_lines(28)
    if not lines:
        print("No log entries yet.")
    for ln in lines:
        s = ln.rstrip()
        if "ERROR" in s or "WARNING" in s or "rate limit" in s or "rejection" in s:
            print(f"{YELLOW}{s[-180:]}{RESET}")
        else:
            print(f"{DIM}{s[-180:]}{RESET}")
    pause()

def terminate_pid(pid, expected_tokens, label):
    cmd = proc_cmdline(pid)
    if not cmd or not all(token in cmd for token in expected_tokens):
        return False, f"Skipped PID {pid}: process identity did not match."
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return True, f"{label}: already stopped."
    except Exception as exc:
        return False, f"Could not stop {label} PID {pid}: {exc}"
    deadline = time.time() + 4
    while time.time() < deadline:
        if not proc_cmdline(pid):
            return True, f"Stopped {label} (PID {pid})."
        time.sleep(0.2)
    try:
        os.kill(pid, signal.SIGKILL)
        return True, f"Force-stopped {label} (PID {pid}) after timeout."
    except Exception:
        return True, f"Stop requested for {label} (PID {pid})."

def stop_all():
    term_clear()
    print_header()
    print(f"{YELLOW}Stopping project sessions only...{RESET}")
    results = []

    # Rotator: only processes whose command line contains this exact project script.
    for pid in find_rotator_pids():
        ok, msg = terminate_pid(pid, ["python", str(ROTATOR)], "Groq Rotator")
        results.append((ok, msg))
    if not find_rotator_pids() and not rotator_health():
        results.append((True, "Groq Rotator is already stopped."))

    # Dedicated web server launched by this panel.
    web_pids = set(find_web_pids())
    saved_web = read_pid("web")
    if saved_web:
        web_pids.add(saved_web)
    for pid in sorted(web_pids):
        ok, msg = terminate_pid(pid, ["opencode", "serve", f"--port {WEB_PORT}"], "OpenCode Web")
        results.append((ok, msg))
    remove_pid("web")

    # The pre-existing OpenCode shared service is explicitly included in Stop All.
    # Match only the exact service command, never arbitrary OpenCode or Python processes.
    for pid, cmd in all_processes():
        if pid == os.getpid():
            continue
        if "opencode" in cmd and "serve" in cmd and "--service" in cmd:
            ok, msg = terminate_pid(pid, ["opencode", "serve", "--service"], "OpenCode shared service")
            results.append((ok, msg))

    # A TUI started by this panel can be stopped from another panel instance.
    saved_tui = read_pid("tui")
    if saved_tui:
        ok, msg = terminate_pid(saved_tui, ["opencode", "--standalone"], "OpenCode TUI")
        results.append((ok, msg))
        remove_pid("tui")

    for ok, msg in results:
        color = GREEN if ok else YELLOW
        print(f"{color}{'✓' if ok else '!'} {msg}{RESET}")

    print("\nNo unrelated Python or OpenCode processes were targeted.")
    pause()

def print_header():
    width = min(max(os.get_terminal_size().columns - 2, 32), 76)
    print(f"{CYAN}{BOLD}╔{'═' * (width - 2)}╗{RESET}")
    title = "SHAROOB AI  |  OPENCODE CONTROL CENTER"
    subtitle = "TERMUX EDITION  •  GROQ KEY ROTATOR"
    print(f"{CYAN}{BOLD}║{title.center(width - 2)}║{RESET}")
    print(f"{CYAN}║{subtitle.center(width - 2)}║{RESET}")
    print(f"{CYAN}{BOLD}╚{'═' * (width - 2)}╝{RESET}")

def menu():
    global WEB_URL
    while True:
        term_clear()
        print_header()
        health = rotator_health()
        if health:
            rot_status = f"{GREEN}ONLINE{RESET}"
            rot_info = f"{health.get('available_keys', '?')}/{health.get('configured_keys', '?')} keys available"
        else:
            rot_status = f"{RED}OFFLINE{RESET}"
            rot_info = "not responding"
        service_url = get_service_url()
        if service_url:
            WEB_URL = service_url
            web_label = f"{GREEN}ONLINE{RESET}"
        else:
            web_label = f"{DIM}OFFLINE{RESET}"
        print(f"\n  GROQ ROTATOR  {rot_status}  {DIM}{rot_info}{RESET}")
        print(f"  WEB SERVER    {web_label}  {DIM}{WEB_URL}{RESET}")
        print(line())
        print(f"  {GREEN}[1]{RESET}  Start Groq Rotator              {DIM}(background){RESET}")
        print(f"  {GREEN}[2]{RESET}  Launch OpenCode in Termux       {DIM}(TUI / foreground){RESET}")
        print(f"  {GREEN}[3]{RESET}  OpenCode in Browser              {DIM}(background server){RESET}")
        print(f"  {RED}[4]{RESET}  Stop All Project Sessions")
        print(f"  {GREEN}[5]{RESET}  Add a Groq API Key")
        print(f"  {GREEN}[6]{RESET}  Logs & Key Status")
        print(line())
        print(f"  {WHITE}[0]{RESET}  Exit")
        print(f"\n{DIM}Project: {PROJECT}{RESET}")
        try:
            choice = input(f"\n{CYAN}Select an option [0-6]: {RESET}").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n")
            break
        if choice == "1":
            start_rotator()
        elif choice == "2":
            launch_tui()
        elif choice == "3":
            start_web()
        elif choice == "4":
            stop_all()
        elif choice == "5":
            add_key()
        elif choice == "6":
            show_logs()
        elif choice == "0":
            term_clear()
            print(f"{GREEN}SHAROOB AI Control Center closed.{RESET}")
            break
        else:
            print(f"{YELLOW}Invalid selection. Choose 0 through 6.{RESET}")
            time.sleep(1)

if __name__ == "__main__":
    if not PROJECT.exists() or not ROTATOR.exists():
        print(f"Project files not found. Expected: {ROTATOR}")
        sys.exit(1)
    try:
        menu()
    except KeyboardInterrupt:
        print("\nControl Center closed.")
