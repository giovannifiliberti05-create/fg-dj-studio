# How FG DJ STUDIO works

[Versione italiana](GUIDA.md) · [Back to the main page](README.md)

The app is in Italian, so this guide gives the button names as you see them, with the English meaning next to them.

- [In short](#in-short)
- [First start](#first-start)
- [The window](#the-window)
- [Auto DJ](#auto-dj)
- [Setlists](#setlists)
- [Playlists and genres](#playlists-and-genres)
- [Chat](#chat)
- [Previewing and rating transitions](#previewing-and-rating-transitions)
- [Mashups and remixes](#mashups-and-remixes)
- [Updates and data](#updates-and-data)
- [Common problems](#common-problems)

## In short

1. You add your songs.
2. The app **splits** each song into four parts (vocals, drums, bass, instruments), called *stems*.
3. It then **analyses** the song: speed (BPM), bars, key, energy, and where the vocals are.
4. With this information the DJ picks the next song, lines up the beats and joins the two with a suitable transition.

Everything happens on your PC: your songs are not uploaded anywhere.

## First start

1. Open the **LIBRERIA** (Library) tab and press **AGGIUNGI** (Add), then **Importa brani** (Import songs) or **Importa cartella** (Import folder). It accepts mp3, wav, flac, m4a, ogg and aiff.
2. Wait until the **STATO** (Status) column says **pronto** (ready). It takes about 1-2 minutes per song, depending on your PC. You can already listen while the app works.
3. Press **AUTO DJ**.

Allow about 150 MB of free space for each split song. To use another folder or drive: **AGGIUNGI** (Add), then **Cartella degli stem** (Stem folder). The app can also move the existing stems there.

## The window

![The main window](foto/libreria.png)

- **The two waveforms at the top** are the songs in the two decks: purple is deck A, white is deck B. The line in the middle is what you are hearing now. If the marks line up, the songs are in time.
- **Decks A and B** have buttons to mute vocals (**VOCE**), drums (**BATTERIA**), bass (**BASSO**) or instruments (**STRUMENTI**). **S** plays only that part. There are also echo, filter, speed and loops.
- **The mixer in the middle** controls highs, mids, lows and volumes. **Right-click** a knob to put it back to the centre. The slider at the bottom moves from one deck to the other.
- **The AUTO DJ bar** shows the next song, the transition and the time left. **MIXA ORA** (Mix now) moves to the next song right away.
- **USCITA AUDIO** (audio output), top right, chooses where the sound goes: headphones, speakers or console. **Automatica** follows the computer: if you switch output or unplug the headphones, the music carries on by itself on the other one.
- **At the bottom** are the tabs, with the chat on the right.

In the library, double-click a song to load it into the free deck. The **DOPO QUESTO** (After this) column tells you how a song fits the one playing:

| | Meaning |
|---|---|
| ● insieme | the two can overlap in time |
| ◐ graduale | the speed changes little by little |
| ○ stacco | hard cut |

## Auto DJ

With **AUTO DJ** on, the app picks and mixes songs by itself.

- **Which songs it uses:** only those **ticked** in the library. After playing one it removes the tick, so it does not repeat it. **TUTTI / NESSUNO** (All / None) ticks or unticks every song shown.
- **How it mixes:** in the **AUTO DJ** tab choose **Carattere** (style: smooth, normal, energetic), **Durata** (length) and **Fantasia** (creativity: how much it rearranges the songs). **Serata** (evening) makes the energy rise song by song (*Che cresce*) or stay constant (*Energia costante*). Further down you can turn single transitions on or off.
- **Which genres:** the **GENERI** (Genres) button limits it to the ones you want.

![Auto DJ settings](foto/auto-dj.png)

If two songs are too different, the DJ may put another one in between to link them.

## Setlists

A setlist is a list of songs in the order you decide. Open the **SCALETTE** tab.

![Setlists](foto/scalette.png)

1. Songs are on the left: add them with **+**, a double-click, or by dragging.
2. The setlist is on the right: drag to reorder, **X** to remove.
3. **PIÙ ADATTI** (Best match) puts the songs that best follow the last one at the top.
4. **AVVIA** (Start) plays it from the beginning, **FERMA** (Stop) goes back to the ticked songs.

Save as many as you like with **NUOVA** (New) and **SALVA COME** (Save as). **PREPARA TU** lets the DJ fill it with the ticked songs.

## Playlists and genres

- **Playlists:** on the left of the library, **+ NUOVA** creates one. Drag songs onto it. Right-click to create subfolders, rename or delete. **SUONA** (Play) makes the Auto DJ use it.
- **Genres:** the app tries to recognise them. If one is wrong or missing, right-click the song, then **Genere**.

## Chat

Commands are written in Italian. Some examples:

| Type | What it does |
|---|---|
| `metti musica` | starts the DJ |
| `metti un po' di house` | plays a song of that genre |
| `solo dance` / `basta rap` / `tutti i generi` | only dance / no more rap / all genres |
| `cambia adesso con un drop` | moves to the next song now, with a drop |
| `prossima transizione lunga e morbida` | makes the next transition long and smooth |
| `togli la voce` / `rimettila` | mutes the vocals / brings them back |
| `avvia la scaletta Festa` | plays the saved setlist called "Festa" |
| `tra 10 minuti alza l'energia` | raises the energy in 10 minutes |
| `ricorda che...` / `cosa ti ricordi?` | remember that... / what do you remember? |
| `aiuto` | shows more examples |

Commands work right away. To **chat freely** you need a free AI model: close the app, open **Installa chat AI** from the Start menu and wait (it downloads about 5-6 GB). It also runs on your PC. It is a small model and can sometimes be wrong, especially about artists and songs.

## Previewing and rating transitions

![The Prove tab](foto/prove.png)

In the **PROVE** (Try out) tab choose two songs and press **ASCOLTA** (Listen) to hear only the transition. **UN'ALTRA** (Another) suggests a different one, **TIENI** (Keep) saves it. The music stops during the preview, so don't use it in front of an audience.

Rate transitions with 👍 and 👎: the DJ will use the ones you like more often. The **STORICO** (History) tab keeps the last 200, so you can rate them later too.

## Mashups and remixes

In the **MASHUP** tab:

- **MASHUP ADESSO** (Mashup now) puts the vocals of another song over the one playing.
- **REMIX CONTINUO** (Continuous remix) blends one song into the next without stopping.

You can choose the songs in the chat: `voce di TITLE sulla base di TITLE` (vocals of the first over the music of the second).

## Updates and data

- When it starts, the app checks for a new version and asks if you want to install it. You can also type `aggiorna` (update) in the chat.
- Library, setlists and memory are kept in `%LOCALAPPDATA%\FG DJ STUDIO`: updates do not touch them.
- Removing a song from the library does not delete the original file.

## Common problems

| Problem | What to do |
|---|---|
| Windows blocks the installer | **More info**, then **Run anyway** |
| The Auto DJ finds no songs | check the ticks, the **GENERI** filter, and that the songs are **pronto** |
| There is no sound | press **USCITA AUDIO** and choose your speakers or headphones |
| Transitions are very simple | the stems are not ready yet, wait for them to finish |
| A song says "file perso" (file missing) | the file was moved or deleted: add it again |
| The stem folder is not found | reconnect the drive and reopen the app, or choose another folder |
| The chat only understands commands | install the AI chat from the Start menu |
| A song is never overlapped | its tempo is not steady (live drums, for example), so the DJ uses a hard cut |
