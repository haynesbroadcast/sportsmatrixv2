# SportsMatrix V2 v0.25 — Control Room updater

Adds **System → Update Firmware** to the web interface. The label is
familiar, but it updates **SportsMatrix application software**, not
Raspberry Pi OS, boot firmware, or HUB75 controller firmware.

## How updates work

- The **preview** channel is a separate, deliberately promoted GitHub
  branch: channel/preview. It points only at builds selected for Pi testing.
  A random new feature branch or GitHub default branch is not automatically
  installed. New builds must be promoted to the channel after CI passes.
- Check for Updates compares the installed commit to the channel.
- Update Firmware requires a separate password, an explicit confirmation,
  and an approved update. It launches a fixed systemd updater job; the
  browser cannot supply a branch, script, or shell command.
- The updater checks for modified tracked source, fetches the approved
  branch, fast-forwards only, installs Python requirements, runs the
  complete test suite, and then restarts the worker and web services.
- On a failed dependency install or test, it restores the previous Git
  commit and restarts the previous services. If the failure happens before
  the checkout changes, the working tree is left untouched.
- Local .env, config/settings.json, downloaded logos, and other ignored
  local files are not replaced by the update. The display service keeps
  running and uses the worker's newly rendered frames after restart.
- Progress is stored in output/update_status.json and shown in Control
  Room; details go to output/update.log.
- Keep Control Room on your trusted local network; it currently uses
  HTTP, not HTTPS, so do not expose its update-password form to the
  public internet.
- This is a **pre-release feature**. A successful CI run is not a
  substitute for testing the button on the actual Raspberry Pi.

## One-time setup on sportsmatrix-lab

First install this version using SSH (the button cannot install itself):

```bash
ssh scoreboard@sportsmatrix-lab
cd ~/sports/sportsmatrixv2-v0.06
git fetch origin
git switch --track origin/feature/v0.25-web-updater
.venv/bin/python -m unittest discover -s tests -v
```

If the tests pass:

```bash
sudo systemctl restart sportsmatrix-v2-worker sportsmatrix-v2-web
bash deployment/enable_updater.sh
```

The setup asks for sudo to install exactly one systemd service and a
restricted sudoers rule. It creates a random update password in .env and
**prints it once**. Save it in your password manager. If you need to
retrieve it later while logged in to the Pi:

```bash
grep '^SPORTSMATRIX_UPDATE_TOKEN=' .env
```

Then open the Control Room **System** tab, click **Check for Updates**,
and, when a new preview-channel build is available, click
**Update Firmware**. Enter that update password when prompted.
The page polls progress through the web-service restart.

The one-time setup must run again if the Pi is reinstalled or its systemd
service/sudoers configuration is removed. Re-running it retains the
existing update password.

## Diagnosing a failed update

```bash
cat output/update_status.json
tail -n 40 output/update.log
sudo journalctl -u sportsmatrix-v2-update -n 50 --no-pager
git status --short
```

If tracked generated images are dirty and block an update, preserve them
before manually cleaning the working tree. Do not delete the logo cache
or your local settings.

## Rollback to v0.24

```bash
cd ~/sports/sportsmatrixv2-v0.06
git switch feature/v0.24-nfl-hybrid-live-focus
sudo systemctl restart sportsmatrix-v2-worker sportsmatrix-v2-web
```

The updater's systemd unit and sudoers rule remain installed but the
older web interface will not expose the button.
