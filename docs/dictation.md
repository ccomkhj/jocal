# Dictate anywhere on your Mac

Hold a key, speak, let go: the words are typed at the cursor, in whatever app you are in. Recording and recognition happen on this Mac. The speech model is loaded when you let go of the key and is gone again once the words are there, about 2 seconds on an M4.

## Set up

```sh
brew install whisper-cpp
xcode-select --install     # Apple's Swift compiler, if you don't have it: the app is built on your Mac
jocal fetch speech         # the speech model, once
jocal dictate              # builds the app and starts it
```

macOS asks for two permissions. **Microphone** is for recording while you hold the key. **Accessibility** is for noticing the key in any app and typing for you. The microphone icon in the menu bar says which one is missing, and dictation works as soon as both are on.

## Use

1. Put the cursor in a text field and hold the **right ⌘ key**.
2. Speak once you see *Listening…* at the bottom of the screen.
3. Let go. The words appear at the cursor.

**Esc** cancels, while you speak or while it transcribes. Pressing another key while you hold the right ⌘ key cancels too, so your shortcuts keep working. A recording stops by itself after 2 minutes and is then transcribed.

`jocal dictate off` quits it, and so does *Quit* in the menu. It doesn't start at login, so run `jocal dictate` again after a restart.

## Settings

They are in `~/.config/jocal/jocal.conf`. Run `jocal dictate` again after a change.

| Setting | What it does |
|---|---|
| `DICTATE_KEY` | The key to hold: `right-command`, `right-option` or `right-control`. |
| `DICTATE_LANGUAGE` | `auto` finds the language each time. A fixed one, like `en` or `de`, is about 1 second faster. |
| `DICTATE_WORDS` | Names and terms it should know how to spell, like `"Jocal, Qwen"`. |
| `DICTATE_NEVER` | Apps it never types into, by bundle id. `osascript -e 'id of app "Notes"'` prints an app's id. |

If Claude Desktop's own dictation uses the same key, both will answer it. Turn that one off, or pick another key here.

## Where it won't type

In these places the words go to the clipboard instead, and you see *Copied. Press ⌘V to paste*:

- terminals, where a wrong word could run as a command, and password managers (the apps in `DICTATE_NEVER`)
- password fields
- anywhere that isn't a text field, or where the app doesn't tell macOS that it is one

## What is kept

Nothing. The recording is a file in `~/.jocal/dictate` until its words are there, or until you cancel. The app then deletes it, and after a crash it does so at the next start. It keeps no history and no log, and it has no network code.

## Limits

- It types what it heard, filler words included. It doesn't rewrite.
- While a password field has the focus, macOS hides the keyboard from other apps, so the key may do nothing there.
- After an update of jocal that changes the app, macOS treats it as a new one, and you grant Accessibility again. `jocal dictate` says when.
- It needs a Mac with Apple Silicon. `jocal transcribe <audio file>` prints the words of a recording, and works without the app.
