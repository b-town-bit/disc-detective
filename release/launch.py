"""The packaged build's program: the app, its self-check (`--self-check [report.json]`), or the app's work as
serve (`serve`: client.Client starts it)."""
import sys

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--self-check":
        from disc_detective import selfcheck
        sys.exit(selfcheck.main(sys.argv[2:]))
    if len(sys.argv) > 1 and sys.argv[1] == "serve":     # (the app's own work, asked of it: client.serve_command)
        from disc_detective.core import main as cli
        sys.exit(cli())
    from disc_detective.app import main
    main()
