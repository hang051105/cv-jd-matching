import argparse
from pathlib import Path

from .errors import PipelineError
from .inspection import run_inspection


def main(argv=None):
    parser = argparse.ArgumentParser(description="Offline source inspection and title inventory")
    commands = parser.add_subparsers(dest="command", required=True)
    inspection = commands.add_parser("inspect")
    inspection.add_argument("--offline", action="store_true")
    inspection.add_argument("--data-dir", type=Path, default=Path(__file__).resolve().parents[1] / "data")
    inventory = commands.add_parser("role-inventory", help="Phase 4B.1 title inventory/discovery; local raw cache only")
    inventory.add_argument("--data-dir", type=Path, default=Path(__file__).resolve().parents[1] / "data")
    validation = commands.add_parser("role-rule-validation", help="Phase 4B.2 proposed title rules and bounded human review")
    validation.add_argument("--data-dir", type=Path, default=Path(__file__).resolve().parents[1] / "data")
    classification = commands.add_parser("role-classify-titles", help="Phase 4B.3 full title classification")
    classification.add_argument("--data-dir", type=Path, default=Path(__file__).resolve().parents[1] / "data")
    resolution = commands.add_parser("role-resolve-descriptions", help="Phase 4B.4 resolve pending records and export final corpus")
    resolution.add_argument("--data-dir", type=Path, default=Path(__file__).resolve().parents[1] / "data")
    clean = commands.add_parser("clean-dedup-corpus", help="Phase 4C selected corpus cleaning and deduplication")
    clean.add_argument("--data-dir", type=Path, default=Path(__file__).resolve().parents[1] / "data")
    clean.add_argument("--near-duplicate-threshold", type=float, default=0.90)
    mining = commands.add_parser("mine-taxonomy", help="Phase 4D taxonomy candidate mining from the Phase 4C canonical corpus")
    mining.add_argument("--data-dir", type=Path, default=Path(__file__).resolve().parents[1] / "data")
    supplemental = commands.add_parser('extend-taxonomy', help='Build evidence-backed Nguyen taxonomy from explicit review decisions')
    supplemental.add_argument('--source-dir', type=Path, required=True)
    supplemental.add_argument('--base-artifact', type=Path, required=True)
    supplemental.add_argument('--decisions', type=Path, required=True)
    supplemental.add_argument('--version', required=True)
    supplemental.add_argument('--data-dir', type=Path, default=Path(__file__).resolve().parents[1] / 'data')
    for name in ("init-taxonomy-review", "build-taxonomy-draft"):
        review = commands.add_parser(name, help="Phase 4E human review workspace and draft validation")
        review.add_argument("--data-dir", type=Path, default=Path(__file__).resolve().parents[1] / "data")
    release_commands = ('build-taxonomy-runtime', 'import-taxonomy', 'publish-taxonomy')
    sync = commands.add_parser('sync-taxonomy-draft', help='Apply a validated reviewed artifact to an existing admin-created draft')
    sync.add_argument('--version', required=True)
    sync.add_argument('--base-version', required=True)
    sync.add_argument('--data-dir', type=Path, default=Path(__file__).resolve().parents[1] / 'data')
    for name in release_commands:
        release = commands.add_parser(name, help='Phase 4F validated versioned taxonomy release')
        release.add_argument('--version', default='1.0.0')
        release.add_argument('--data-dir', type=Path, default=Path(__file__).resolve().parents[1] / 'data')
    expansion = commands.add_parser('expand-it-corpus', help='Expand local IT scope, clean/deduplicate and mine pending taxonomy proposals')
    expansion.add_argument('--base-data-dir', type=Path, default=Path(__file__).resolve().parents[1] / 'data')
    expansion.add_argument('--data-dir', type=Path, required=True)
    semantic = commands.add_parser('review-corpus-taxonomy', help='Build an evidence-backed draft from explicit corpus semantic decisions')
    semantic.add_argument('--data-dir', type=Path, required=True)
    semantic.add_argument('--base-artifact', type=Path, required=True)
    semantic.add_argument('--decisions', type=Path, required=True)
    semantic.add_argument('--output-dir', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == 'review-corpus-taxonomy':
            from .taxonomy_review import build_corpus_taxonomy_review
            build_corpus_taxonomy_review(args.data_dir, args.base_artifact, args.decisions, args.output_dir)
        elif args.command == 'expand-it-corpus':
            from .corpus_export import run_it_scope_expansion
            from .corpus_clean_export import run_clean_dedup
            from .taxonomy_mining import run_taxonomy_mining
            progress = lambda message: print(message, flush=True)
            run_it_scope_expansion(args.base_data_dir, args.data_dir, progress=progress)
            run_clean_dedup(args.data_dir, progress=progress)
            run_taxonomy_mining(args.data_dir, progress=progress)
        elif args.command == 'extend-taxonomy':
            from .taxonomy_mining import build_supplemental_taxonomy
            build_supplemental_taxonomy(args.source_dir, args.base_artifact, args.decisions,
                                       args.data_dir, args.version)
        elif args.command == 'sync-taxonomy-draft':
            import asyncio
            from .taxonomy_release_mongo import sync_reviewed_draft

            asyncio.run(sync_reviewed_draft(args.data_dir, args.version, args.base_version,
                                            progress=lambda m: print(m, flush=True)))
        elif args.command in release_commands:
            from .taxonomy_release import build_release

            if args.command == 'build-taxonomy-runtime':
                build_release(args.data_dir, args.version, progress=lambda m: print(m, flush=True))
            else:
                import asyncio
                from .taxonomy_release_mongo import import_release

                asyncio.run(import_release(args.data_dir, args.version, publish=args.command == 'publish-taxonomy',
                                           progress=lambda m: print(m, flush=True)))
        elif args.command == "inspect":
            run_inspection(args.data_dir, offline=args.offline, progress=lambda message: print(message, flush=True))
        elif args.command == "role-inventory":
            from .role_inventory import run_role_inventory

            run_role_inventory(args.data_dir, progress=lambda message: print(message, flush=True))
        elif args.command == "role-rule-validation":
            from .role_rule_validation import run_role_rule_validation

            run_role_rule_validation(args.data_dir, progress=lambda message: print(message, flush=True))
        elif args.command == "role-classify-titles":
            from .role_title_classification import run_title_classification

            run_title_classification(args.data_dir, progress=lambda message: print(message, flush=True))
        elif args.command == "role-resolve-descriptions":
            from .corpus_export import run_description_resolution

            run_description_resolution(args.data_dir, progress=lambda message: print(message, flush=True))
        elif args.command == "clean-dedup-corpus":
            from .corpus_clean_export import run_clean_dedup

            run_clean_dedup(args.data_dir, threshold=args.near_duplicate_threshold, progress=lambda message: print(message, flush=True))
        elif args.command == "mine-taxonomy":
            from .taxonomy_mining import run_taxonomy_mining

            run_taxonomy_mining(args.data_dir, progress=lambda message: print(message, flush=True))
        elif args.command in {"init-taxonomy-review", "build-taxonomy-draft"}:
            from .taxonomy_review import run_taxonomy_review

            run_taxonomy_review(args.data_dir, build=args.command == "build-taxonomy-draft",
                                progress=lambda message: print(message, flush=True))
    except KeyboardInterrupt:
        if args.command == 'extend-taxonomy':
            parser.exit(130, 'Supplemental taxonomy interrupted; database unchanged.\n')
        if args.command in release_commands or args.command == 'sync-taxonomy-draft':
            parser.exit(130, 'Taxonomy release interrupted; publication requires successful DB verification.\n')
        if args.command in {"init-taxonomy-review", "build-taxonomy-draft"}:
            parser.exit(130, "Taxonomy review interrupted; check taxonomy_review/summary.json.\n")
        if args.command == "mine-taxonomy":
            parser.exit(130, "Taxonomy mining interrupted; check taxonomy_mining/summary.json.\n")
        if args.command == "clean-dedup-corpus":
            parser.exit(130, "Cleaning interrupted; check corpus/summary.json.\n")
        if args.command == "role-resolve-descriptions":
            parser.exit(130, "Description resolution interrupted; check final/summary.json.\n")
        if args.command == "inspect":
            parser.exit(130, "Inspection interrupted; lock released. Check inspection/summary.json.\n")
        if args.command == "role-inventory":
            parser.exit(130, "Role inventory interrupted; lock released. Check role_filter/summary.json.\n")
        if args.command == "role-classify-titles":
            parser.exit(130, "Title classification interrupted; check classification/summary.json.\n")
        parser.exit(130, "Rule validation interrupted; check role_filter/validation/summary.json.\n")
    except (PipelineError, OSError) as exc:
        if args.command == 'extend-taxonomy':
            parser.exit(1, f'Supplemental taxonomy failed: {exc}\n')
        if args.command in release_commands or args.command == 'sync-taxonomy-draft':
            parser.exit(1, f'Taxonomy release failed: {exc}\n')
        label = {"review-corpus-taxonomy": "Corpus semantic review", "expand-it-corpus": "IT scope expansion", "inspect": "Inspection", "role-inventory": "Role inventory", "role-rule-validation": "Rule validation", "role-classify-titles": "Title classification", "role-resolve-descriptions": "Description resolution", "clean-dedup-corpus": "Corpus cleaning", "mine-taxonomy": "Taxonomy mining", "init-taxonomy-review": "Taxonomy review", "build-taxonomy-draft": "Taxonomy draft"}[args.command]
        parser.exit(1, f"{label} failed: {exc}\n")


if __name__ == "__main__":
    main()
