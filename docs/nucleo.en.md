# The security core, explained

Everything that decides whether Diogenes does something lives in `core/trust`. It is kept small so that you can read all of it in an afternoon, expert or not. This is the guided tour. [Versión en español](nucleo.md).

> This code is reviewed automatically (agents and CI). That is no substitute for a human security expert.

## The idea in one sentence

A language model can be fooled; code can't. So the model only **proposes**, and the core **decides**, based on who is asking, where each piece of data came from, and what is about to happen.

## Follow one action from start to finish

You say: “email Ana that I'm running late”.

1. **`identity.py` — who is speaking?** The channel (console, web, Telegram…) authenticates you and creates an `Origin`: channel, user and node. Nothing a message says can change it. This file also knows who owns what (an account, a PC) and who it is shared with.
2. **`provenance.py` — where did each value come from?** Outside content (an email, a web page) never reaches the model: it is stored, and the model gets a label, `@correo1`. If it later uses that label as a recipient, the core knows somebody else picked that recipient. Once the model has seen anything from outside, only what you typed word for word is trusted.
3. **`policy.py` — what level is it?** LIBRE (free), DIRECTO (direct), CONFIRMA (confirm) or PROHIBIDO (forbidden), according to a table (`configuracion/politicas.json`) with a floor in code that the table cannot lower. Anything unknown is CONFIRMA. Outside data in a sensitive argument, a new recipient or an attachment raise the level. Nothing lowers it.
4. **`inspect.py` — does it smell wrong?** It spots paths that hold keys, commands that hide what they do, and secrets, even encoded ones. It is a safety net: it can only raise the level.
5. **`lock.py` and `limits.py` — is this a good time?** If you have locked Diogenes, or something keeps repeating, it stops.
6. **`approvals.py` and `factors.py` — is it really you?** CONFIRMA creates a single-use token bound to that exact action. It takes your own second factor: a passkey (whose challenge is the hash of the action) or your TOTP code plus a Yes. Somebody else's won't do.
7. **`guardian.py` — the gate.** It puts all of the above together. If the answer is yes, it hands out a single-use receipt that expires in a minute, and `perform` is the only way to run anything: with no receipt, or another action's receipt, nothing happens.
8. **`audit.py` — what was written down?** One line per decision, chained and signed. Changing, deleting or trimming the log shows. It stores no text and no secrets.

`secrets.py` just describes the shape of the place where keys are kept.

## What to check if you review it

- That no tool can be called without `perform`.
- That every `except` ends in “no”.
- That nothing lowers a level: look for `max(` in `policy.py`.
- That a token, a code, a signature and a receipt each work exactly once.
- That everything carries the user, and that it is always the conversation's user.

## What it cannot do

- There is no complete defence against malware already running under your own Windows or Linux account.
- `inspect.py` does not recognise every dangerous command there is: that is why commands always need a second factor.
- Side channels (which tool is called, how long it takes, whether it fails) are not fully closed.
