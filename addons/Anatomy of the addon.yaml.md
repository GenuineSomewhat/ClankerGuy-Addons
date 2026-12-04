# Anatomy of the addon.yaml

To make sure the bot recognizes what on earth the addon is and does, it needs a metadata file which contains some crucial info, and that file is addon.yaml. This file has crucial info that helps it get recognized by !help, have an identity, and have custom command modifiers.

## ADDON_NAME:
Defines the name

## ADDON_PREFIX
defines the prefix for logging and cross addon command calling.

## MAIN_FILE
shows what the main file is for the addon.

`MAIN_FILE` can point to either a `.cga` file or a `.py` addon file.

## TRUSTED
Gives the addon permission to run high-impact actions, such as:

- push( )
- pull( )
- save( )
- save_overwrite( )
- update( )

without TRUSTED being True, these actions will not work.

## COMMAND_PREFIX
Defines a custom command prefix for the addon instead of just using '!'.

## HELP_CATEGORY
Tells !help which category the help commands the addon provides go in.

## HELP_COMMANDS
A list of commands inside the addon that get added to !help

Formatted like:
```yaml
HELP_COMMANDS:
  '@admins': Mentions all admins in the group.
  '@devs': Mentions all developers in the group.
  '@all': Mentions everyone in the group (admin only).
```

## REQUIRES (or REQUIRES_ADDONS)
Declare addon dependencies that must load first.

Accepted formats:

```yaml
REQUIRES:
  - BaseAddon
  - mentions
```

or

```yaml
REQUIRES: BaseAddon, mentions
```

Matching can use an addon's ADDON_NAME or ADDON_PREFIX.

If a required addon is missing, ambiguous, or fails to load, this addon will not load.