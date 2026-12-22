"""Compare complete JSON and binary files using each built-in solution."""
from chalkstep import compile_source, decode_program, dumps, pack, workbook


def main():
    original_size = binary_size = 0
    print("Exercise           JSON     Binary")
    for lesson in workbook():
        program = compile_source(lesson.solution, lesson.id + ".chalk")
        text = dumps(program).encode("utf-8")
        data = pack(program)
        if any(decode_program(blob) != program for blob in (text, data)):
            raise RuntimeError("round trip changed " + lesson.id)
        original_size += len(text)
        binary_size += len(data)
        print(f"{lesson.id:16} {len(text):6} {len(data):10}")
    saved = 100 * (original_size - binary_size) / original_size
    print(f"{'Total bytes':16} {original_size:6} {binary_size:10}  {saved:.1f}% smaller")


if __name__ == "__main__":
    main()
