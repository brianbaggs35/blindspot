# Source code for white-box pentests

A white-box pentest is given the code of the target. The code is imported once, kept on this machine, read by the source-code tools, and shown a few lines at a time where a tool found something. It never leaves the machine unless an administrator allows part of it to go to an AI provider.

## Importing the code

On the pentest page of a white-box pentest, the **Source code** card takes a zip or tar archive (`.zip`, `.tar`, `.tar.gz`, `.tar.xz`, `.tar.bz2`) of at most 200 MB. Only an administrator can import, replace or remove the code, and not while the pentest is running.

The archive is not trusted:

- Its type is read from its first bytes, never from its name.
- Every path is checked before anything is written. An absolute path, a `..`, a name the file system cannot hold or a path that is too long refuses the whole archive.
- Only plain files and folders are kept. Links, devices and other special files are left out and counted, so an archive cannot point outside the code.
- The `.git` folder is left out, because a repository's own settings can make `git` run programs.
- What is written is counted as it is written, so an archive that claims to be small cannot unpack into something large: at most 50,000 files, 100 MB for a file and 1 GiB in all.
- A repository download has one folder around everything; that folder is removed.
- Files are made readable and never executable. The account the tools run as can enter a pentest's folder to read them, and cannot list what other folders there are.

The card then shows the file name, how many files and how much space, the main languages, how many entries were left out and the archive's SHA-256. Importing again replaces the code and switches the AI permission off. Every import, removal and change of the AI permission is in the audit trail, with sizes and the fingerprint and never the code. Deleting the pentest forever deletes its code.

## What the tools read

The source-code tools (see [Tools](tools.md#source-code-tools-white-box)) are given a path inside the imported code and can only be used on a white-box pentest that has code. A tool run is checked like any other, and an attempt to use one on another box, or with no code, says so in words.

A result holds the **place** of each finding (a file path, a line and an end line) and never the code: the parsers drop the matched code, and a secret a tool finds is not stored. Gitleaks runs with `--redact` and TruffleHog without verifying anything, so a found key is never used against a service.

## Viewing the code at a finding

On a result's friendly view, a finding that has a place has **View code**. It opens the lines around the place, with the finding's own lines marked. The server reads them from the imported code when asked; anything that looks like a secret (what the app's redaction recognises, such as a `password`, `token` or `api_key` with a value, and any long run of letters and digits) is replaced with `[hidden]`, and the dialog says so. Anyone who can see the pentest can view the code; nothing is sent anywhere.

## The AI switch

Off by default. When an administrator turns **Let pieces of the code go to the AI** on (after being asked to confirm that the client has agreed), an agent that reads a source-code result may be shown, for each place, a few lines around it, with secrets hidden. Findings a tool tagged as secrets are never quoted at all. With the switch off the AI is told only where a tool found something, and a source-code result that an agent reads back is not shown to it. The switch can be turned off at any time, and replacing the code turns it off. Who turned it on and when is shown on the card and in the audit trail.

## Importing the output of a tool that ran elsewhere

The import dialog of the results page reads the output of the eight tools too. Imported output is kept as it was pasted, so use Gitleaks with `--redact` and do not import TruffleHog output that holds secrets you do not want kept.
