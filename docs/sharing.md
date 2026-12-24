# Run the model on another machine

The model can run on a bigger machine (a Mac Studio on your desk, or a rented Linux GPU server) while Pi or Claude Code run on your laptop. jocal connects the two with [Tailscale](https://tailscale.com), so nothing is exposed to the internet, the traffic is encrypted end to end, and the same address works at home, at the office and on a rented server.

## Connect two machines

**On the machine that shares** (install Tailscale and run `tailscale up` once):

```sh
jocal fetch          # once
jocal share          # starts the model, puts the key gate in front of it on your tailnet and prints your invite
# jocal: sharing 4b, 9b on oMLX at https://studio.tail1234.ts.net:8443, to tailnet devices with a key
# jocal: an invite for you (me), shown once. On another of your machines on this tailnet, run: jocal connect studio
# jocal: and paste it when asked:
#   jocal-invite-eyJ1cmwiOi…
```

**On your laptop** (on the same tailnet):

```sh
jocal connect studio        # paste the invite at the prompt (it doesn't echo); checks the key, saves it (mode 600)
jocal pi --remote studio    # or set REMOTE=studio in the config
```

An invite is one string carrying the share's URL and your key. The key is never a command-line argument, so it stays out of shell history and the process list; to connect from a script or a password manager, pipe the invite in (`pbpaste | jocal connect studio`).

`studio` is now a remote: your name for that share. The banner then says `prompts go to studio only`. A session on a remote starts and stops nothing on either machine, and takes its models, window and read cap from the share.

## When a remote can't be reached

When a remote can't be reached, connect, a session, `jocal status` and `jocal doctor` all say why in one line, and who acts: you (check Tailscale here, or the URL) or the remote's owner (`jocal share` for a key gate or model that is down, `jocal key rotate <you>` for a refused key). With `REMOTE` set, `jocal status` leads with that remote (or says it isn't connected, naming `jocal connect`), and folds the local model pin warnings its sessions don't need into one line.

## Share with a team

Each person gets their own key with `jocal key add alice`, which prints her invite to send her (the key is shown once; only its hash is kept). A lost or leaked key is replaced with `jocal key rotate alice`: the old key is refused from her next request, and she connects again with the fresh invite. `jocal key revoke alice` shuts her out on her next request, and `jocal status` shows who has one, and `jocal key list` also when each key was last used and how many requests it made. To give someone outside your tailnet access, [share the device](https://tailscale.com/kb/1084/sharing) with them in Tailscale. Every request is logged with the person's name in `~/.jocal/share/access.log`. On a llama-server box, raise `SLOTS` so several people can run sessions at once.

## How it works

The runtime still listens on 127.0.0.1 only. `share.py`, a small key gate, listens on 127.0.0.1:`SHARE_PORT`, checks the key and passes only `/v1/…` requests through, and `tailscale serve` publishes the gate at `https://<machine>.<tailnet>.ts.net:SHARE_HTTPS_PORT`. `jocal unshare` takes it off the tailnet and leaves the model running; `jocal down` stops it (and refuses while it's shared, unless `--force`). `jocal connect` refuses plain `http://` outside your tailnet, so prompts never cross a network unencrypted.

A Mac stays awake while it shares (`caffeinate`, held for as long as the key gate runs), so `jocal unshare` or a reboot lets it sleep again. After a reboot or a crash the share is still published on the tailnet with nothing behind it; `jocal status` and `jocal doctor` say so, and `jocal share` brings it back.

## On a Linux GPU server

Off Apple Silicon, `RUNTIME=auto` picks [llama.cpp](https://github.com/ggml-org/llama.cpp)'s `llama-server` instead of oMLX, with GGUF models (`GGUF_MODELS`, `PIN_GGUF_MODELS`, in `~/models/gguf`). Everything else works the same, including local sessions on the server:

```sh
# install llama.cpp built for your GPU (docs/build.md in llama.cpp), Node, Pi and Tailscale; then:
git clone https://github.com/ccomkhj/jocal && cd jocal && ./install.sh
jocal doctor && jocal fetch && jocal share
```

llama-server serves one model at a time: `jocal share --9b` (or `jocal up --9b`) picks which, and a session on another model is refused, naming the one that runs. The GGUF pins start on `main`, and `jocal status` says so. Once a model works for you, put its commit in `PIN_GGUF_MODELS`.

## Limits

- `netcut.sb` allows loopback only, so it blocks the tailnet too. Use it to check local sessions, not remote ones.
- A session on a remote is only as private as the machine that runs the model. A rented server is someone else's hardware.
- llama-server's multi-model router mode is still experimental, so a Linux server serves one model at a time.
