<div align="center">

<img src="packaging/satchel.svg" width="112" alt="">

# Satchel

**Clipboard history for your iPhone, Mac and Linux computer, side by side.**
Copy something new on one, and what you copied on the others is still here.

<img src="docs/satchel.png" width="880" alt="Satchel's window: an iPhone lane, a MacBook lane and a lane for this laptop, each with its own clips. The clip a paste would give now is tinted.">

</div>

## What it does

- **A lane for each device.** You always know where a clip came from. The one you'd paste now is tinted.
- **Click to copy it again.** It syncs to your other devices like any copy, and stays in its own lane.
- **Search every device at once**, pin what you keep needing, delete a clip or clear a whole lane, and undo it.
- **Always saving.** A small service records copies whether or not the window is open.
- **Careful with secrets.** Clips that look like passwords or codes are masked and left out of search. Pause saving
  with one click.

<div align="center">
<img src="docs/open.png" width="600" alt="One clip opened in full, with buttons to delete or copy it">
<img src="docs/narrow.png" width="265" alt="The same window made narrow, showing one lane at a time with tabs">
</div>

> [!NOTE]
> Satchel is new, and has only been used on one laptop (CachyOS, Hyprland). It's made for one iPhone, one Mac and one
> Linux computer. It isn't made by, affiliated with or endorsed by Apple.

## How it works

Satchel runs on the Linux computer. [UClip](https://github.com/narasaka/universal-clipboard) keeps the clipboards in
sync, and Satchel saves what passes through.

```mermaid
flowchart LR
    iphone["iPhone"] <-->|"Wi-Fi or USB"| uclip
    mac["Mac, with UClip"] <-->|Tailscale| uclip
    subgraph linux [Linux computer]
        uclip["UClip"] --> recorder["satchel service"] --> db[("history")]
        db <--> window["Satchel window"]
    end
```

The iPhone needs no app. The iPhone and the Mac are each optional.

## Set up

Commands are for Arch and its relatives. For the UClip part on Ubuntu or Fedora, see
[UClip's guide](https://github.com/narasaka/universal-clipboard/blob/main/docs/ubuntu-fedora.md).

### 1. Linux: sync

```sh
sudo pacman -S --needed go tailscale usbmuxd wl-clipboard
sudo systemctl enable --now tailscaled
sudo tailscale up

go install github.com/narasaka/universal-clipboard/cmd/uclip@v0.3.5
~/go/bin/uclip setup
```

With a firewall, let your own Tailscale devices reach UClip, and let the iPhone be found on Wi-Fi. For `ufw`:

```sh
sudo ufw allow in on tailscale0 to any port 8377 proto tcp
sudo ufw allow 5353/udp
```

### 2. Mac

Install [Tailscale](https://tailscale.com/download/mac) and sign in with the same account. Then, with
[Homebrew](https://brew.sh):

```sh
xcode-select --install
brew install go
go install github.com/narasaka/universal-clipboard/cmd/uclip@v0.3.5
~/go/bin/uclip setup
```

Copy something on each computer and paste it on the other. If it doesn't arrive, `~/go/bin/uclip status` on either
says whether it sees the other.

### 3. iPhone

You need iOS 17.4 or newer, and a USB data cable the first time only.

> [!IMPORTANT]
> Pairing lets the Linux computer reach more of the phone than its clipboard, so only do this on one you trust. To take
> it back, go to **Settings → General → Transfer or Reset iPhone → Reset → Reset Location & Privacy**.

1. Unlock the iPhone, connect it to the Linux computer, and tap **Trust**.
2. On the Linux computer, run:

   ```sh
   ~/go/bin/uclip setup --iphone --wifi
   ```

3. If it asks for Developer Mode, turn it on in **Settings → Privacy & Security → Developer Mode**. The phone
   restarts. Unlock it, confirm, and press Enter in the terminal.
4. When setup finishes, unplug the cable. Both have to be on the same network; the iPhone's own hotspot counts.

`journalctl --user -u uclip -f` says `Ready for native text copy and paste` once the phone is connected.

### 4. Linux: Satchel

1. Install what the window needs.

   ```sh
   sudo pacman -S --needed clang git curl python wayland libxcb libxkbcommon freetype2 harfbuzz fontconfig \
       vulkan-icd-loader adwaita-fonts
   ```

2. Install [Blood](https://github.com/anomalyco/blood) 0.0.22, the language it's written in.

   ```sh
   curl -fsSLO https://github.com/anomalyco/blood/raw/v0.0.22/tools/install/install.sh
   sh install.sh --version 0.0.22
   ```

3. Build and install Satchel, for your user only.

   ```sh
   git clone https://github.com/7HR4IZ3/satchel && cd satchel
   ./setup.sh      # wgpu-native, in ~/.local
   ./build.sh
   ./install.sh
   ```

Satchel is now in your launcher, and saving. `./install.sh --remove` uninstalls it and leaves your history.

### 5. A keyboard shortcut

Point any shortcut at `~/.local/bin/satchel toggle`. It opens the window, or closes it if it's open. For Hyprland with a
Lua config, this is <kbd>Super</kbd> + <kbd>V</kbd> and a floating window:

```lua
hl.bind("SUPER + V", hl.dsp.exec_cmd(os.getenv("HOME") .. "/.local/bin/satchel toggle"))
hl.window_rule({ match = { class = "^(satchel)$" }, float = true, center = true, size = { 1040, 720 } })
```

If something else already uses the key, put `hl.unbind("SUPER + V")` first.

## Use it

| Key | |
|---|---|
| Just type, or <kbd>Ctrl</kbd> + <kbd>F</kbd> | Search |
| <kbd>Tab</kbd> | Move between clips and buttons |
| <kbd>Enter</kbd> | Copy the chosen clip |
| <kbd>P</kbd>, <kbd>O</kbd>, <kbd>Delete</kbd> | Pin, open or delete the chosen clip |
| <kbd>Ctrl</kbd> + <kbd>Z</kbd> | Undo a delete |
| <kbd>Esc</kbd> | Go back, then close |

The `satchel` command does the same from a terminal: `satchel list --query milk`, `satchel copy 12`, `satchel pause`.
See `satchel --help`.

## Your history

- It's in `~/.local/share/satchel`, on this computer only. Only your user can read it, but it **isn't encrypted**.
- Spotting passwords is a guess, and a password copied on the iPhone can be saved. Press **Saving** to pause first.
- Each device keeps its last 5,000 clips, plus anything pinned. Deleted clips are erased after 30 seconds.
- It saves text only, and only what reaches this computer. Copies made while it's off or disconnected aren't saved.

## When something's wrong

<details>
<summary><b>The window says “Not saving”</b></summary>

Run `systemctl --user restart satchel`, then `journalctl --user -u satchel -n 20`. If it says UClip isn't reachable, run
`~/go/bin/uclip status`.

</details>

<details>
<summary><b>iPhone copies don't arrive</b></summary>

- If you've just installed `usbmuxd`, unplug the phone and plug it back in, or Linux won't be allowed to open it.
- Unlock the phone, and check both are on the same network.
- `~/go/bin/uclip stop --iphone` and `~/go/bin/uclip start --iphone` reconnect it without pairing again.

</details>

<details>
<summary><b>Mac copies don't arrive</b></summary>

Both computers have to be awake and signed in to the same Tailscale account. `~/go/bin/uclip peers` lists who's visible.
If the Mac is there but copies don't come, check the firewall rule in step 1.

</details>

## Work on it

| | |
|---|---|
| [`recorder/`](recorder) | `satchel.py`, the command and the service. Python, no packages needed |
| [`app/`](app) | The window: `state.blood` is what it knows, `draw.blood` the screens, `look.blood` the colours and icons |
| [`pkg/`](pkg) | Blood's `ui` library, v0.0.22, without its tests |
| [`tests/`](tests) | Made-up clips, and a script that draws the window's main states |

The window only runs `satchel` and draws what it says, so if it closes or crashes, nothing is lost.

```sh
export PATH="$HOME/.blood/bin:$PATH" BLOOD_CC="$HOME/.local/wgpu-native/wgpu-cc"
blood test app && blood lint app
python3 -m unittest recorder/test_satchel.py
```

To see the design without opening a window or using your real clips:

```sh
mkdir -p /tmp/shots
python3 tests/demo.py /tmp/demo $(systemctl --user show satchel -p MainPID --value)
SATCHEL_DATA=/tmp/demo SATCHEL_CLI=$PWD/recorder/satchel.py tests/shots.sh /tmp/shots
```

## Thanks

[UClip](https://github.com/narasaka/universal-clipboard) does the hard part, the syncing. The window is drawn with
[Blood](https://github.com/anomalyco/blood) and [wgpu-native](https://github.com/gfx-rs/wgpu-native), in the
[Inter](https://rsms.me/inter/) typeface.

## License

[MIT](LICENSE). Blood's `ui` ([MIT](pkg/LICENSE), [notices](pkg/THIRD-PARTY-NOTICES.md)) and Inter
([OFL](app/fonts/LICENSE.txt)) keep their own.
