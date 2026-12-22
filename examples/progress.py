"""Grade two in-memory submissions. No answer files or solution access needed."""
from pathlib import Path

from chalkstep import course_progress, load_course
from chalkstep.progress import render_progress


def main():
    path = Path(__file__).with_name("workshop.course.json")
    course = load_course(path.read_text(encoding="utf-8"))
    answers = {"double": "input x; print x+x;", "clamp": "input score; print score;"}
    report = course_progress(answers, course=course)
    print(render_progress(report))


if __name__ == "__main__":
    main()
