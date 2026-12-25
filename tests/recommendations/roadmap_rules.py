"""Independent check of a multi-term roadmap, derived only from the catalogue data.

It deliberately imports nothing from app.recommendation or app.services, so a
mistake in the roadmap builder cannot hide behind shared reasoning.
"""


def check_roadmap(
    catalog,
    roadmap,
    *,
    passed,
    in_progress,
    first_term_codes,
    later_credits,
    track_id,
    path_id,
) -> list[str]:
    """Return readable rule violations; an empty list means the roadmap is sound.

    The first term is the student's own list, so the credit cap and the
    track / graduation-path membership rules apply from the second term on.
    """
    program = catalog.program
    courses = {c.code: c for c in catalog.courses}
    terms = list(roadmap.terms)
    errors: list[str] = []
    if not terms:
        return ["the roadmap has no term"]

    first = [c.code for c in terms[0].courses]
    if first != list(first_term_codes):
        errors.append(f"term 1 is {first}, expected {list(first_term_codes)}")

    tracks = {t.id: set(t.choice_group_ids) for t in program.track_selection.tracks}
    paths = {p.id: set(p.course_codes) for p in program.graduation_selection.paths}
    track_groups = set().union(*tracks.values())
    path_codes = set().union(*paths.values())

    done = set(passed) | set(in_progress)
    seen: set[str] = set()
    expected_term = None
    for number, term in enumerate(terms, 1):
        codes = [c.code for c in term.courses]
        here = (term.year, term.semester)
        if term.semester not in (1, 2):
            errors.append(f"term {number} {here} is not a main term")
        if expected_term and here != expected_term:
            errors.append(f"term {number} is {here}, expected {expected_term}")
        expected_term = (term.year, 2) if term.semester == 1 else (term.year + 1, 1)
        if bool(term.given) != (number == 1):
            errors.append(f"term {number} has given={term.given}")
        if not codes:
            errors.append(f"term {number} is empty")
        unknown = [code for code in codes if code not in courses]
        if unknown:
            errors.append(f"term {number} has unknown courses {unknown}")
        codes = [code for code in codes if code in courses]
        credits = sum(courses[code].credits for code in codes)
        if not unknown and term.credits != credits:
            errors.append(f"term {number} reports {term.credits} credits, courses add to {credits}")
        if number > 1 and credits > later_credits:
            errors.append(f"term {number} has {credits} credits, above the cap {later_credits}")
        for code in codes:
            if code in seen:
                errors.append(f"term {number}: {code} appears twice")
            seen.add(code)
            if code in passed:
                errors.append(f"term {number}: {code} was already passed")
            if code in in_progress:
                errors.append(f"term {number}: {code} is already in progress")
            # `done` holds only earlier terms, so a same-term prerequisite fails.
            for clause in courses[code].prerequisites:
                if not done & set(clause):
                    errors.append(
                        f"term {number}: {code} needs one of {clause} in an earlier term"
                    )
            if number == 1:
                continue
            groups = set(courses[code].choice_group_ids)
            if track_id and groups and groups <= track_groups - tracks[track_id]:
                errors.append(f"term {number}: {code} belongs to another track")
            if path_id and code in path_codes - paths[path_id]:
                errors.append(f"term {number}: {code} belongs to another graduation path")
        done |= set(codes)

    if not path_id:
        later = {c.code for t in terms[1:] for c in t.courses} & path_codes
        if later and not any(later <= codes for codes in paths.values()):
            errors.append(f"courses of different graduation paths are mixed: {sorted(later)}")

    missing = _missing(program, courses, done, tracks, track_id, paths, path_id)
    if roadmap.status == "complete":
        errors += [f"status is complete but {item}" for item in missing]
        if roadmap.reason:
            errors.append(f"status is complete but reason is {roadmap.reason!r}")
        if roadmap.missing_courses or roadmap.missing_groups or roadmap.missing_credits:
            errors.append("status is complete but something is reported missing")
    elif roadmap.status == "partial":
        if not missing:
            errors.append("status is partial but nothing is missing")
        if not roadmap.reason:
            errors.append("status is partial but the reason is empty")
        for course in roadmap.missing_courses:
            if course.code in done:
                errors.append(f"{course.code} is reported missing but is taken")
    else:
        errors.append(f"unknown status {roadmap.status!r}")
    return errors


def _missing(program, courses, done, tracks, track_id, paths, path_id) -> list[str]:
    """What still stands between `done` and the end of the programme."""
    missing = []
    excluded = set(getattr(program, "excluded_from_total", []) or [])
    earned = sum(
        courses[code].credits
        for code in done
        if code in courses and code not in excluded and courses[code].counted_in_total
    )
    if earned < program.total_credits:
        missing.append(f"only {earned} of {program.total_credits} total credits are reached")

    # "required_excluded" courses (defence, PE) sit outside the programme total.
    for code, course in courses.items():
        if course.requirement_type == "required" and code not in done:
            missing.append(f"required course {code} is not taken")

    def group_gaps(group_ids):
        gaps = []
        for group in program.choice_groups:
            if group.id not in group_ids:
                continue
            got = sum(
                courses[code].credits
                for code in done
                if code in courses and group.id in courses[code].choice_group_ids
            )
            if got < group.required_credits:
                gaps.append(f"group {group.id} has {got} of {group.required_credits} credits")
        return gaps

    every_track = set().union(*tracks.values())
    missing += group_gaps({g.id for g in program.choice_groups} - every_track)
    if track_id:
        missing += group_gaps(tracks[track_id])
    elif tracks and all(group_gaps(ids) for ids in tracks.values()):
        missing.append("no track has all its choice groups filled")

    if path_id:
        lacking = sorted(paths[path_id] - done)
        if lacking:
            missing.append(f"graduation path {path_id} still needs {lacking}")
    elif paths and not any(codes <= done for codes in paths.values()):
        missing.append("no graduation path is satisfied")
    return missing
