"""Help text for the ColliderTalk Media Box (sent by private message)."""

HELP_TEXT = """ColliderTalk Media Box -- Help

---------------------------------

⏯️ PLAYBACK
p <song/url> -- Play song or URL
u <url> -- Play Direct URL (Youtube, Vimeo, Facebook, TikTok Live, Dailymotion, Instagram, Twitter)
s -- Stop
x -- Pause / Resume
n -- Next Song
b -- Previous song
v <0-250> -- Set Volume
e <speed> -- Set Playback speed (e.g. e 1.5)
j <seconds> -- Jump to a position in seconds (e.g. j 90 = 1:30)
ff [sec] / rw [sec] -- Seek forward / back
t -- Show current time
ct -- Show current title
oras -- Announce the current time right away (audio, over the song)

---------------------------------

📻 RADIO BROADCAST
rf <frequency or station id> -- Plays FM Radio Stations
ra <frequency or station id> -- Plays AM Radio Stations
Wx <station id> -- Plays NOAA Weather Radio Streams

---------------------------------

⚠️ EAS ACTIVATIONS
AA -- Turns On The Alert Activation for when an EAS Alert is Received on Stations
AO -- Turns off the Alert Activation
ALT Type -- Selects the Way you want the alert To sound (Example: Siren, Display, Or Voice)
ALT Test [warning | watch | advisory] -- Tests the EAS Alert tone

---------------------------------

📋 QUEUE
q <song> -- add to queue
queue -- View queue
qd <#> -- Remove from queue
pq -- Play Queue
sh -- Shuffle queue
m <2/3/4> -- Repeat mode: 2 = once, 3 = repeat one, 4 = repeat all
un -- Toggle autoplay

---------------------------------

⭐ FAVORITES
fe -- Add Playing track to Favorites
fl -- List Favorites
pf <#> -- Play Favorite
fer <#> -- Remove Favorite

---------------------------------

📂 PLAYLISTS
pl -- List playlists (pl <#> plays one)
pln <name> -- Create playlist
ad <name> -- Add playing track to playlist
glp <#> -- Send a playlist file to the channel
del <playlist> <#> -- Remove a song from a playlist
dlp <#> [1/2] -- Download whole playlist (zip, MP3/MP4)

---------------------------------

💾 LOCAL FILES
lf <folder or file> -- Browse & play a local folder or Play a local file directly
n / b -- Next / Prev in local queue

---------------------------------

🤖 AI ASSISTANT
ai <question> -- Ask the AI

---------------------------------

🎵 LYRICS
ly [title] -- Get lyrics. 'ly' alone = currently playing song; 'ly <title>' = search a specific song

---------------------------------

⚙️ SETTINGS
un -- Toggle autoplay
ytm -- YouTube Music: searches and autoplay play official Topic songs only
yt -- Back to normal YouTube search (all videos)
xf <sec> -- Crossfade: seconds of overlap before the song ends (0=off)
l <url> -- Play a direct/raw audio stream link (e.g. Icecast/Shoutcast radio) -- no yt-dlp, straight to MPV
j <seconds> -- Jump to a position in seconds (e.g. j 90 = 1:30)
t -- Show current time
ct -- Show current title
oras -- Announce the current time right away (audio, over the song)
lang <code> -- Change language
lock -- Lock the bot to admins only (type lock again to unlock)
cg <male/female/neutral> -- Set bot gender (male/female/neutral)
cn <nick> -- Change bot nickname
dv <vol> -- Set default volume

---------------------------------

🎵 SPOTIFY
sp <song> -- Play via Spotify
sp link -- Link Spotify account
sp status -- Spotify status

---------------------------------

🔧 ADMIN
adminadd / admindel / adminlist -- Manage bot admins
orasinterval <off/1/5/30/60> -- Set the auto time announcement (every X minutes), alias: k
tm -- Show the list of Bot Clock voice packs (Time, Time 1, Time 2...)
tm1, tm2, ... -- Switch the active voice pack
tmm -- Back to the DEFAULT ("Time") voice pack
dl -- Download current track
ytup -- Update yt-dlp
potup -- Install/update the PO Token provider plugin (needed for YouTube to work right now)
rs -- Restart the bot (asks for a delay and a reason, then reconnects)
qt -- Quit bot
re -- Create a private channel (number -> name -> quality) or make an existing channel private
lc -- Lock channel (your current channel; others need to PM you before they can join)
ulc -- Unlock channel

---------------------------------

💬 MESSAGING
pm <name> <message> -- Send a PM to someone by name
bingo -- Start a bingo game for players on the server (bingo stop to cancel)
Type 'about' for bot info.

---------------------------------

📻 DJ RADIO -- Help
dj -- start the 24-hour DJ radio (the DJ follows the bot PC's clock)
dj off -- stop the radio (s, p, u and other play commands also stop it)
dj now -- who is on air and what's next
dj lineup -- the whole day's schedule
n -- another song from the same DJ
dj greet on / dj greet off -- join greetings (admin)
Songs never repeat, on any DJ or day."""
