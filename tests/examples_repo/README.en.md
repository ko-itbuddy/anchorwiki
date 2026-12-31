# Gungye Wiki examples

[한국어](README.md)

Invented examples to try [Gungye Wiki](https://github.com/ko-itbuddy/gungye-wiki) with. The shop, the library and the bookshop are not real.

| Folder | What is in it | Wiki |
|---|---|---|
| `shop/` | refund and coupon code (Python) and the policy documents | `shop/kb` |
| `town-library/` | the rules of a town library (in Korean) | `town-library/kb` |
| `bookshop/` | screen code (TypeScript) and server code (Java), for trying a map | none |

## Try it

1. Install Gungye Wiki; the [Gungye Wiki README](https://github.com/ko-itbuddy/gungye-wiki#readme) says how. It gives you the command `gye`. The example wikis can be read from version 0.8.0 on; `gye --version` tells yours.

2. Get this repository and go into it. Leave out `--depth`: the evidence in the wikis names earlier commits.

   ```sh
   git clone https://github.com/ko-itbuddy/anchorwiki-examples
   cd anchorwiki-examples
   ```

3. Ask. The examples are written in Korean, so ask in Korean.

   ```sh
   gye answer --kb shop/kb "환불 가능 기간은 어디서 검사해?"
   gye answer --kb town-library/kb "책은 며칠 동안 빌릴 수 있어?"
   ```

The first question means "where is the refund period checked?". The table of evidence in the answer names the file and the lines (`refunds.py:12-14`) and the commit they were read at. `[heuristic:미확인]` marks a fact that nobody has confirmed yet.

Without `gye`, in a clone of Gungye Wiki: `uv run scripts/answer.py --kb <full path of shop/kb here> "question"`.

## License

The [Elastic License 2.0](LICENSE), as Gungye Wiki: source available, not an open source license.

A program makes this repository from `examples/` of Gungye Wiki. Do not change it here; open an issue or a pull request at Gungye Wiki.
