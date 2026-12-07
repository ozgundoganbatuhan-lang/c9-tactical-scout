"""Agent roles and utility classes, keyed by the ability IDs used in GRID feeds.

Utility classes follow the category brief's priority order:
placeable sentinel utility > recon > smokes > reactive stall > flashes.
"""
from __future__ import annotations

AGENT_ROLE = {
    "astra": "Controller", "brimstone": "Controller", "clove": "Controller", "harbor": "Controller",
    "omen": "Controller", "viper": "Controller",
    "chamber": "Sentinel", "cypher": "Sentinel", "deadlock": "Sentinel", "killjoy": "Sentinel",
    "sage": "Sentinel", "vyse": "Sentinel", "veto": "Sentinel",
    "breach": "Initiator", "fade": "Initiator", "gekko": "Initiator", "kay/o": "Initiator",
    "skye": "Initiator", "sova": "Initiator", "tejo": "Initiator",
    "iso": "Duelist", "jett": "Duelist", "neon": "Duelist", "phoenix": "Duelist", "raze": "Duelist",
    "reyna": "Duelist", "waylay": "Duelist", "yoru": "Duelist",
}

# Utility class per ability. Anything not listed is "movement/other" and hidden by default.
UTILITY_CLASS = {
    # Placeable / sentinel setups (highest priority in the brief)
    "trapwire": "placeable", "spycam": "placeable", "alarmbot": "placeable", "turret": "placeable",
    "nanoswarm": "placeable", "razorvine": "placeable", "shear": "placeable", "trademark": "placeable",
    "sonic-sensor": "placeable", "barrier-mesh": "placeable", "gravnet": "placeable", "barrier-orb": "placeable",
    "steel-garden": "placeable", "lockdown": "placeable", "rendezvous": "placeable",
    # Recon / information
    "recon-bolt": "recon", "owl-drone": "recon", "haunt": "recon", "prowler": "recon", "trailblazer": "recon",
    "seekers": "recon", "zero-point": "recon", "wingman": "recon", "stealth-drone": "recon", "fakeout": "recon",
    "nightfall": "recon", "hunter's-fury": "recon",
    # Smokes / vision blockers
    "dark-cover": "smoke", "sky-smoke": "smoke", "poison-cloud": "smoke", "toxic-screen": "smoke",
    "nebula-dissipate": "smoke", "stars": "smoke", "cyber-cage": "smoke", "ruse": "smoke", "cove": "smoke",
    "high-tide": "smoke", "cascade": "smoke", "cloudburst": "smoke", "viper's-pit": "smoke",
    # Reactive / stall / area denial
    "snake-bite": "stall", "incendiary": "stall", "slow-orb": "stall", "fault-line": "stall", "aftershock": "stall",
    "mosh-pit": "stall", "hot-hands": "stall", "paint-shells": "stall", "nova-pulse": "stall",
    "gravity-well": "stall", "seize": "stall", "special-delivery": "stall", "guided-salvo": "stall",
    "frag-ment": "stall", "shock-bolt": "stall", "orbital-strike": "stall", "arc-rose": "flash",
    "undercut": "stall", "saturate": "stall", "rolling-thunder": "stall", "annihilation": "stall",
    "reckoning": "stall", "storm-surge": "stall", "thrash": "stall", "null-cmd": "stall", "armageddon": "stall",
    "meddle": "stall",
    # Flashes / blinds
    "flashpoint": "flash", "guiding-light": "flash", "flash-drive": "flash", "paranoia": "flash",
    "curveball": "flash", "blindside": "flash", "leer": "flash", "dizzy": "flash", "refract": "flash",
    "relay-bolt": "stall",
}

CLASS_LABEL = {
    "placeable": "Placeable setups",
    "recon": "Recon / info",
    "smoke": "Smokes",
    "stall": "Stall / area denial",
    "flash": "Flashes",
    "other": "Movement / other",
}
CLASS_ORDER = ["placeable", "recon", "smoke", "stall", "flash", "other"]

# Abilities whose cast position ~ where the utility ends up (placed near the caster).
PLACED_AT_CASTER = {
    "trapwire", "alarmbot", "turret", "nanoswarm", "razorvine", "shear", "trademark", "sonic-sensor",
    "barrier-mesh", "barrier-orb", "spycam", "lockdown", "rendezvous", "steel-garden",
}

# Counter tools Cloud9 can bring against a class of threat, grouped by what the tool actually DOES.
# A scan (Recon Bolt, Haunt, Owl Drone) only shows where things are; it does not remove a turret
# or a tripwire. Only damage tools destroy a setup; a suppress disables it for a few seconds.
COUNTER_TOOLS = {
    "placeable": {
        "reveal": ["recon-bolt", "owl-drone", "haunt"],
        "destroy": ["shock-bolt", "paint-shells", "blast-pack", "aftershock", "frag-ment", "guided-salvo"],
        "disable": ["zero-point"],
    },
    "operator": {
        "blind": ["flashpoint", "guiding-light", "flash-drive", "paranoia", "curveball", "blindside", "dizzy",
                  "arc-rose", "leer", "refract"],
        "smoke": ["dark-cover", "sky-smoke", "toxic-screen", "cloudburst", "poison-cloud", "cove", "ruse"],
        "stall": ["seize", "fault-line"],
    },
}
COUNTER_ACTION_ORDER = {"placeable": ["reveal", "destroy", "disable"], "operator": ["blind", "smoke", "stall"]}
# Verb used in the counter-plan sentence for each action.
COUNTER_VERB = {"reveal": "scan it with", "destroy": "break it with", "disable": "suppress it with",
                "blind": "blind it with", "smoke": "smoke it off with", "stall": "pin it with"}


def utility_class(ability: str | None) -> str:
    return UTILITY_CLASS.get(ability or "", "other")


def role(agent: str | None) -> str:
    return AGENT_ROLE.get(agent or "", "Unknown")


def pretty(name: str | None) -> str:
    if not name:
        return "?"
    special = {"kay/o": "KAY/O", "hunter's-fury": "Hunter's Fury", "viper's-pit": "Viper's Pit"}
    return special.get(name, " ".join(w.capitalize() for w in name.replace("-", " ").split()))
