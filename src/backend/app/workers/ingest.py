import sys

from app.workers._runner import run_worker

if __name__ == "__main__":
    if "--g1-probe" in sys.argv:
        from app.ingest.g1_probe import main

        sys.exit(main())
    if "--g1-discovery" in sys.argv:
        from app.ingest.g1_discovery import main

        sys.exit(main())
    if "--g1-measure" in sys.argv:
        from app.ingest.g1_measure import main

        sys.exit(main())
    if "--derive-policy" in sys.argv:
        from app.ingest.live_policy import main

        sys.exit(main())
    if "--wave2-live-session" in sys.argv:
        from app.ingest.live_session import main

        sys.exit(main())
    if "--g3-third-venue" in sys.argv:
        from app.ingest.g3_third_venue import main

        sys.exit(main())
    if "--g1-targeted" in sys.argv:
        from app.ingest.g1_targeted import main

        sys.exit(main())
    sys.exit(run_worker("ingest"))
