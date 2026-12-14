"""synthctl: see the clock and force slow on or off for a demo.

    synthctl status       what the clock says, the override, ping shaping
    synthctl slow on      slow now, until `slow auto` (needs sudo)
    synthctl slow off     never slow, until `slow auto` (needs sudo)
    synthctl slow auto    follow the clock again (needs sudo)
"""

import json
import subprocess
import sys

from . import config, shaper, site


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if args[:1] == ["status"] or not args:
        info = site.status(config.load())
        try:
            dev = shaper.interface()
            info["ping_shaping_on"] = shaper.applied(dev)
            info["interface"] = dev
        except (OSError, RuntimeError, subprocess.CalledProcessError) as e:
            info["ping_shaping_on"] = "unknown (%s)" % e
        print(json.dumps(info, indent=2))
        return 0
    if args[0] == "slow" and len(args) == 2 and args[1] in ("on", "off", "auto"):
        try:
            config.set_mode(args[1])
        except PermissionError:
            print("Run it with sudo.", file=sys.stderr)
            return 1
        print("Mode is %s. The site follows at once, ping within two seconds." % args[1])
        return 0
    print(__doc__.strip(), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
