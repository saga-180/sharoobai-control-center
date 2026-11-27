SHAROOB AI - OpenCode Control Center (Termux)

INSTALL
1. Extract this ZIP into:
   ~/OpenCode-Project/
   (The existing groq-rotator folder must remain there.)

2. In Termux, run:
   cd ~/OpenCode-Project
   sh install.sh

3. Start the dashboard:
   sharoobai

MENU
1. Start Groq Rotator in the background.
2. Launch OpenCode TUI in standalone mode; the dashboard returns after exit.
3. Start a dedicated OpenCode web server in the background on 127.0.0.1:28571.
   The dashboard stays open and displays the URL and login details.
   Press O to request opening the URL in Android's default browser.
4. Stop only this project's known Rotator/Web/TUI sessions and the exact
   pre-existing `opencode serve --service` process.
5. Add a Groq key using hidden input; keys.json remains mode 600.
6. Show key status and recent rotator logs.
0. Exit.

FILES
- Dashboard: ~/OpenCode-Project/control-center.py
- Runtime state/PIDs/logs: ~/OpenCode-Project/.sharoobai/
- Existing Groq keys and rotator logs remain in groq-rotator/.

SECURITY
- The dashboard never prints Groq API key values.
- It does display the OpenCode Web password so you can sign in from Chrome.
- The web server binds to 127.0.0.1 only (this phone).
- Stop All uses exact process matching; it does not kill arbitrary Python processes.
- No OpenCode database, cli.json, service.json, or existing key file is overwritten.
