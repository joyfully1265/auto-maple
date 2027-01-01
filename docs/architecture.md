# Auto Maple architecture

Auto Maple captures frames of the game and sends keys and mouse input. Each box except the game is a thread, and they share their results through global variables.

```mermaid
flowchart LR
    game["Game"] -- frames --> capture["Capture"]
    capture -- "frames, position" --> loop["<b>Main loop</b>"]
    capture -- frames --> notifier["Notifier"]
    capture -- frames --> monsters["Monster detection"]
    capture -- frames --> potions["Potions"]
    notifier -- "runes, follow figures, alerts" --> loop
    monsters -- monsters --> attacker["Attacker"]
    loop -- "keys, mouse" --> keys["Game"]
    attacker -- keys --> keys
    potions -- keys --> keys
```

## Main loop

It runs the routine step by step. Before each step, it does these if needed:

```mermaid
flowchart LR
    figure["Solve a follow figure"] --> map["Go back to the right map"] --> buff["Cast buffs"] --> rune["Solve a rune"] --> run["<b>Run the step</b>"] --> figure
```

### Alerts

```mermaid
flowchart LR
    elite["Elite boss"] & black["Black screen"] & rune["Unsolved rune"] --> notifier["Notifier"] -- alert --> stop["Bot stops"]
```

### Follow figure

```mermaid
flowchart LR
    figure["Follow figure"] --> solve
    subgraph repeat["Last commands repeat"]
        solve["Solve"] -- failed --> alert["Alert"]
    end
    solve -- solved --> routine["Routine"]
    alert --> stop["User stops bot"]
```

## Routines

```text
Routine
├─ Point
│  └─ Command
├─ Label
├─ Goto
├─ Setting
└─ Branch
   └─ Routine
```

### Sample routine

```mermaid
sequenceDiagram
    participant R as Routine
    participant A as Point A
    participant B as Point B
    participant C as Point C, every 60 s
    R->>A: run
    activate A
    A-->>R: done
    deactivate A
    R->>R: check intervals: C is due
    R->>C: run
    activate C
    C-->>R: done
    deactivate C
    R->>B: run
    activate B
    B-->>R: done
    deactivate B
```

## Movement

Routines use a recorded layout of the map. Quanah navigation uses exported game data.

## Attacking

The attacker works by itself, so a routine only has to move the character.

## Quanah

### Timeout handling

```mermaid
flowchart LR
    timeout["Timeout"] --> extract["Extract"] --> navigation["Navigation"] --> routine["Routine"]
    style extract stroke-dasharray: 5 5
```

### Rest command

```mermaid
flowchart LR
    rest["Rest"] --> entrance["Go to entrance"] --> navigation["Navigation"] --> routine["Routine"]
```

## Debug

Logs and saved frames go into the `debug` folder next to the project.
