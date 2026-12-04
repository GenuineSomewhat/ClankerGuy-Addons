# CGA Syntax Reference

This document explains the current CGA runtime used by the addon system, including what each action does.

## 1) What a .cga file can contain

A .cga file supports:

- Top-level Python code: imports, constants, helper functions.
- One or more hear(...) { ... } blocks.
- Optional top-level inhibit("command") calls.

Top-level code runs once when the addon loads. hear(...) code runs when a message matches.

## 2) hear(...) listener syntax

### Basic listener

```cga
hear("hello") {
    reply("hi")
}
```

For non-command listeners, matching is case-insensitive substring match.

### Command listener

```cga
hear("ping") -cmd {
    reply("pong")
}
```

-cmd means command style matching using the active command prefix.

### Command prefix override on one listener

```cga
hear("ping") ("@") -cmd {
    reply("pong")
}
```

This listener uses @ping instead of the default prefix for this rule.

### Store full heard text in vars

```cga
hear("remember") -cmd -store("last_message") {
    reply(vars["last_message"])
}
```

The -store("name") modifier saves the full triggering text into vars["name"].

## 3) wait() behavior

wait() inside a hear block registers a one-time follow-up handler for that same user_id.

```cga
hear("save") -cmd {
    reply("Are you sure? (yes/no)")
    wait() {
        if recievedMsg = yes {
            reply("Saved")
        } elif recievedMsg = no {
            reply("Canceled")
        }
    }
}
```

Important behavior:

- The wait block receives the follow-up message context, not the original message context.
- recievedMsg and receivedMsg are both available aliases.
- passThrough() or pass_through() inside wait lets normal dispatch continue for that follow-up message.

## 4) Actions and helpers

In CGA, use actions as standalone helpers, not as ctx methods.

Preferred CGA style uses flags where applicable:

- call("...") -cmd instead of calling call_cmd directly
- save("...") -overwrite instead of calling save_overwrite directly
- update("...") -name or -profile instead of passing mode text

The helper aliases (call_cmd, save_overwrite, update with mode) still exist internally, but the flag style above is the intended authoring syntax.

### reply(message, image_url=None)

Sends a chat reply.

- message: text to send (converted to string).
- image_url: optional image URL attachment.

Example:

```cga
reply("hello")
reply("look", "https://example.com/image.png")
```

### call(command_text)

Dispatches command_text as if a user sent it.

- Can trigger bot commands or cross-addon command handlers.
- Inhibit rules still apply.

Example:

```cga
call("!help")
```

### call(... ) with -cmd flag

For command-style dispatch, use call with the -cmd modifier.

Example:

```cga
call("help") -cmd
call("ping") ("@") -cmd
```

Notes:

- call("help") -cmd uses the active command prefix.
- call("ping") ("@") -cmd uses @ as an override prefix for this call.

### push(payload)

Sends raw payload to GroupMe bot API.

- Trusted-only action.
- payload should be a dict matching GroupMe payload shape.
- In a Faye subtopic, sends to that subtopic using the user-token API. Only
  `text`, `attachments`, and `bot_id` fields are accepted there; `bot_id` is
  ignored. In the main group, it uses the bot API as before.

Example:

```cga
push({"text": "raw send"})
```

### pull(path)

Performs GroupMe API GET and returns parsed response payload.

- Trusted-only action.
- path is an API path like groups/{group_id}.

Example:

```cga
group = pull("groups/{group_id}")
reply(group["name"])
```

### save(info, location, line=None)

Writes text to a file location through bot save handler.

- Trusted-only action.
- line omitted means append/handler default behavior.

Example:

```cga
save("new line", "notes.txt")
save("replace-ish", "notes.txt", 3)
```

### save(... ) with -overwrite flag

Use the -overwrite modifier when you want overwrite behavior.

- Trusted-only action.

Example:

```cga
save("reset", "notes.txt") -overwrite
save("replace line 3", "notes.txt", 3) -overwrite
```

### update(... ) with -name or -profile flags

Updates bot profile attributes.

- Trusted-only action.
- Use -name to change bot display name.
- Use -profile to change bot profile image.

Example:

```cga
update("My Bot Name") -name
update("https://example.com/pfp.png") -profile
```

### hasRole(role_name)

Returns true if user has role.

Role lookup order:

- Admin users automatically pass.
- Global roles file at bot root.
- Addon-local roles file (roles.json or roles.yaml in addon dir).

Example:

```cga
if hasRole("admin") {
    reply("ok")
}
```

### hasArgs

Boolean indicating whether listener received extra args.

- For -cmd rules: text after trigger.
- For non-cmd rules: remaining text after matched pattern removal.

### passThrough() and pass_through()

Marks current listener as non-terminal and allows later listeners/core handlers to continue.

### inhibit(command_name)

Globally blocks a command key while addon is loaded.

- Usually called at top level.
- Blocked calls return: Error: Command inhibited by <addon name>

### _cga_msg_eq(actual, expected)

Case-insensitive trimmed string equality helper.

Useful in wait confirmations:

```cga
if _cga_msg_eq(recievedMsg, "yes") {
    reply("confirmed")
}
```

## 5) ctx and context variables

### ctx is now read-only inspection context

In CGA, ctx is context-only and does not expose action methods.

Available fields:

- ctx.text
- ctx.text_lower
- ctx.sender
- ctx.user_id
- ctx.data
- ctx.command_prefix
- ctx.addon_name
- ctx.is_admin
- ctx.trusted

Not available on ctx in CGA:

- ctx.reply(...)
- ctx.call(...)
- ctx.push(...)
- ctx.pull(...)
- ctx.save(...)
- ctx.update(...)

Use standalone helpers instead.

### ctx.data and data are read-only in CGA

- The runtime isolates data from the original webhook payload.
- The CGA-visible view is read-only.

### Direct convenience variables

These are injected globally for easier scripting:

- text
- sender
- userId
- groupId
- messageId
- commandPrefix
- addonName
- isAdmin
- isTrusted
- args
- data

Getter helpers are also available:

- getText()
- getSender()
- getUserId()
- getGroupId()
- getMessageId()
- getArgs()

args/getArgs behavior:

- hear("...") -cmd: everything after command trigger.
- Non-command listener: message with matched pattern removed.
- wait block: waited follow-up message text.

## 6) Security and trust model

Set TRUSTED in addon.yaml.

- Untrusted addons can still use safe helpers like reply, call, hasRole.
- Trusted is required for push, pull, save, save_overwrite, update.
- Untrusted CGA runtime also blocks dangerous built-ins/imports for better safety.

## 7) Quick modern style example

```cga
hear("admins") -cmd {
    if hasArgs {
        reply("Are you sure? (yes/no)")
        wait() {
            if _cga_msg_eq(recievedMsg, "yes") {
                push({"text": sender + " says: " + args})
            } else {
                reply("Canceled")
            }
        }
    } else {
        reply("Usage: !admins <message>")
        passThrough()
    }
}
```
