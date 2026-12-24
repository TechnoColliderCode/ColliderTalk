"""TeamTalk server command errors, independent of the native client SDK."""

# BearWare's published ClientError enum supplies the numeric identifiers.
# https://www.bearware.dk/teamtalksdk/v5.22a/docs/C-API/_team_talk_8h.html
MESSAGES = {
    1000: "The server could not understand the command.",
    1001: "The server does not support this command.",
    1002: "A required command parameter was missing.",
    1003: "The server and client protocol versions are incompatible.",
    1004: "The server does not support the selected audio codec.",
    1005: "The username is invalid.",
    2000: "The server password is incorrect.",
    2001: "The channel password is incorrect.",
    2002: "The account credentials are invalid or the account does not exist.",
    2003: "The server has reached its user limit.",
    2004: "The channel has reached its user limit.",
    2005: "This account or connection is banned from the server.",
    2006: "Your server account does not have permission for this action.",
    2008: "The upload would exceed the channel's disk quota. Choose a smaller file, free space in the channel if permitted, or ask a server administrator to increase its quota.",
    2010: "The channel operator password is incorrect.",
    2011: "The selected audio bitrate exceeds the server's limit.",
    2012: "The server has reached its login limit for this IP address.",
    2013: "The server has reached its channel limit.",
    2014: "The server is limiting rapid commands. Wait a moment and try again.",
    2015: "You are banned from this channel.",
    2016: "The server has reached its simultaneous file transfer limit. Wait for a transfer to finish and try again.",
    3000: "You must log in before performing this action.",
    3001: "You are already logged in.",
    3002: "Join a channel before performing this action.",
    3003: "You are already in that channel.",
    3004: "A channel with that name already exists.",
    3005: "The channel no longer exists.",
    3006: "The user could not be found.",
    3007: "The ban could not be found.",
    3008: "The transfer no longer exists. Start a new transfer if needed.",
    3009: "The server could not open the file. Check the file and its permissions.",
    3010: "The server account could not be found.",
    3011: "The file could not be found on the server. Refresh the file list and try again.",
    3012: "A file with that name already exists. Choose a different name.",
    3013: "File sharing is disabled on the server.",
    3015: "The channel still contains users.",
    3016: "The server's login service is unavailable. Try again later.",
    3017: "The channel could not be hidden.",
}


def describe(number, server_message="", upload=None):
    """Return a readable cause, with the server detail and code for diagnostics."""
    try:
        code = int(number)
    except (TypeError, ValueError):
        code = None
    detail = "".join(c for c in str(server_message or "") if c.isprintable() or c in "\n\t").strip()[:1000]
    message = MESSAGES.get(code, "The server rejected the request.")
    if code == 3009 and upload is True:
        message = ("The server could not open the upload. After cancellation, wait for "
                   "the server to release the file, then select Retry upload and choose the file again.")
    if detail and detail.casefold().rstrip(".") != message.casefold().rstrip("."):
        message += "\n\nServer response\n" + detail
    if code is not None:
        message += f"\n\nTeamTalk error {code}."
    return message
