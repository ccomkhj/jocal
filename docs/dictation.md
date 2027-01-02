# Dictate anywhere on your Mac

Hold a key, speak, let go: the words are typed at the cursor, in whatever app you are in. Recording and recognition happen on this Mac. The speech model is loaded when you let go of the key and is gone again once the words are there, about 2 seconds on an M4.

Hold a second key with it and your words are a request instead: "reply that Thursday works", or "make this formal" with some text selected. jocal's local model writes the text, and you see it before it goes anywhere.

## Set up

```sh
brew install whisper-cpp
xcode-select --install     # Apple's Swift compiler, if you don't have it: the app is built on your Mac
jocal fetch speech         # the speech model, once
jocal dictate              # builds the app and starts it
```

Requests also need the runtime and the model that `jocal pi` uses. If `jocal ask "say hello"` answers, they are there.

macOS asks for two permissions. **Microphone** is for recording while you hold the key. **Accessibility** is for noticing the key in any app and typing for you. The microphone icon in the menu bar says which one is missing, and dictation works as soon as both are on.

## Use

1. Put the cursor in a text field and hold the **right ⌘ key**.
2. Speak once you see *Listening…* at the bottom of the screen.
3. Let go. The words appear at the cursor.

**Esc** cancels, while you speak or while it transcribes. Pressing another key while you hold the right ⌘ key cancels too, so your shortcuts keep working. A recording stops by itself after 2 minutes and is then transcribed.

### Ask for text

1. Put the cursor where the text should go. To change some text, or to reply to it, select it.
2. Hold the **right ⌘ and right ⌥ keys** and say what you want. You can also add the right ⌥ key while you already speak.
3. Let go of either. What the model wrote appears on a card at the bottom of the screen.
4. Press **Return** to insert it, or **Esc** to close the card. The card has buttons for both, and one to copy the text.

| Selected | You say |
|---|---|
| nothing | "Tell Anna that Friday works, and ask her to bring the contract." |
| nothing | "Shell command to list the ten largest files in this folder." |
| a message you got | "Reply that I can't make it and suggest Friday." |
| your own draft | "Make this more formal." or "Translate this to German." |
| any text | "When is this due?" |

While the card is up, Return and Esc belong to it, and every other key goes to your app as usual. To change what the card says, hold both keys again and say how: "shorter", "in German", "say Friday instead". For something unrelated, close the card first. Inserting replaces what is selected.

It is a small model, so **read what it wrote before you press Return**. It is good at short messages, typos, tone, translations and shortening. It can get a fact, a name or a command wrong, it may open or end a formal text with a made-up *Dear Sender* or *[Your Name]*, and it knows nothing about your mails or files beyond the text you selected.

### Start and stop

`jocal dictate off` quits it, and so does *Quit* in the menu. To have it start by itself when you log in, set `DICTATE_AT_LOGIN=yes` and run `jocal dictate` once more.

## Settings

They are in `~/.config/jocal/jocal.conf`. Run `jocal dictate` again after a change.

| Setting | What it does |
|---|---|
| `DICTATE_KEY` | The key to hold: `right-command`, `right-option` or `right-control`. The second key for a request is right ⌥, or right ⌘ if this is `right-option`. |
| `DICTATE_LANGUAGE` | `auto` finds the language each time. A fixed one, like `en` or `de`, is about 1 second faster. |
| `DICTATE_WORDS` | Names and terms it should know how to spell, like `"Jocal, Qwen"`. |
| `DICTATE_ALWAYS` | Apps it types into even when they show macOS no text field, by bundle id. The common terminals are listed. |
| `DICTATE_AT_LOGIN` | `yes` starts it when you log in. |
| `WRITE_PORT` | Where the model for requests listens while one is being written, on this Mac only. |
| `MODELS` | The first model listed answers requests. |
| `DICTATE_NEVER` | Apps it never types into and never reads a selection from, by bundle id. None by default. `osascript -e 'id of app "Notes"'` prints an app's id. |

If Claude Desktop's own dictation uses the same key, both will answer it. Turn that one off, or pick another key here.

## Where it types

In any text field, including terminals, password managers and password fields, since the words never leave your Mac. Dictation types one line and never presses Return, so nothing runs or is sent until you do that.

Where an app shows macOS no text field, or is in `DICTATE_NEVER`, the words go to the clipboard instead, and you see *Copied. Press ⌘V to paste*. The words stay off your other devices, and are marked so that clipboard managers don't keep them. Not every manager respects the mark.

For a request there are three more rules:

- It is inserted only if the app you asked in is still in front. Otherwise it is copied.
- A text of several lines is pasted, since a typed line break can send a chat message. Your clipboard is put back a second later.
- In the apps of `DICTATE_ALWAYS`, a text of several lines is only copied. Pasted into a terminal, its lines could run.

## Memory

Nothing stays in memory between uses. The speech model is there for about 2 seconds. For a request, the 4B model (about 3 GB) is loaded while you speak and is gone about a second after the card appears. It is a copy of its own, so a running `jocal pi` session is not shared or disturbed, but both are in memory then.

## What is kept

Nothing. The recording is a file in `~/.jocal/dictate` until its words are there, or until you cancel. The app then deletes it, and after a crash it does so at the next start. It keeps no history and no log. macOS cuts the transcriber and the model for requests off from the network (`netcut.sb`), and the app has no network code.

The text you select is read only when you make a request, and never from a password field. It goes to the model on this Mac, even if `REMOTE` names another machine. That model caches no prompts on disk, and its log holds sizes and times, not text. Passwords, PINs, health and other private matters are treated like any other text.

## Limits

- Without the second key it types what it heard, filler words included. It doesn't rewrite.
- It sees a selection only where the app shows it to macOS. Where an app doesn't, the model gets your words alone.
- While a password field has the focus, macOS may hide key presses from other apps. jocal then looks at the keys ten times a second instead. Spoken passwords also come out with normal spelling, capitals and punctuation.
- After an update of jocal that changes the app, macOS treats it as a new one, and you grant Accessibility again. `jocal dictate` says when.
- It needs a Mac with Apple Silicon. `jocal transcribe <audio file>` prints the words of a recording, and works without the app.
