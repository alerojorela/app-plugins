# Indented LISP — Conversion Format

Converts LISP code between standard parenthesized syntax and an
indentation-based format where nesting is expressed through indentation
instead of parentheses.

## Configuration

| Variable       | Default      | Description                          |
|----------------|--------------|--------------------------------------|
| `LISP_DIALECT` | `"racket"`   | LISP runtime: `"racket"` or `"CL"`. |
| `INDENT_STYLE` | `"expanded"` | `"expanded"` or `"compact"` (see below). |

## Indentation styles

The `INDENT_STYLE` variable controls how `render_indent` lays out
the code. Both styles produce valid indented format that reconverts
to the same parenthesized LISP.

### expanded (default)

The predicate goes alone on the head line. Every argument gets its
own indented line.

```lisp
(defun suma (a b) (+ a b))
```

```
defun
	suma
	a
		b
	+
		a
		b
```

```lisp
(pred1 a (b c) (pred2 d (pred3 e (print))))
```

```
pred1
	a
	b
		c
	pred2
		d
		pred3
			e
			·
				print
```

### compact

Atoms share the head line with the predicate until the first
sub-expression. More horizontal, less vertical.

```lisp
(defun suma (a b) (+ a b))
```

```
defun suma
	a b
	+ a b
```

```lisp
(pred1 a (b c) (pred2 d (pred3 e (print))))
```

```
pred1 a
	b c
	pred2 d
		pred3 e
			·
				print
```

---

## Basic rules

| Rule | Parenthesized | Indented |
|------|---------------|----------|
| Expression | `(pred arg1 arg2)` | `pred arg1 arg2` |
| Nesting | `(pred (sub a) b)` | see below |
| Wrapper `·` | `((bindings...))` | see below |
| Brackets | `[x 1]` | `[x 1]` (inline) |
| Quotes | `'(1 2 3)` | `'(1 2 3)` (opaque) |
| Comments | `; text` | `; text` (inline) |

## Conversion examples

All examples below use the **expanded** style.

### Simple expressions

```lisp
(+ 1 2 3)
```

```
+
	1
	2
	3
```

---

### Nested expressions

```lisp
(if (> x 10) (print x) (print y))
```

```
if
	>
		x
		10
	print
		x
	print
		y
```

---

### Atoms after sub-expressions

Each atom gets its own line, so they remain separate arguments.

```lisp
(if (> x 10) "Menor" "Mayor")
```

```
if
	>
		x
		10
	"Menor"
	"Mayor"
```

---

### Wrapper `·` — CL double-paren bindings

The `·` marker represents an empty `()` wrapper that has no atoms
of its own, only grouped children.

```lisp
(let ((x 1) (y 2)) (+ x y))
```

```
let
	·
		x 1
		y 2
	+
		x
		y
```

The `·` at indent level 1 tells the converter: "wrap everything
indented below in an extra `()`". Without it, `x 1` and `y 2`
would be direct children of `let`, producing `(let (x 1) (y 2) (+ x y))`
instead of `(let ((x 1) (y 2)) (+ x y))`.

---

### Wrapper `·` — single-binding let

```lisp
(let ((str "Hello, world!")) (string-upcase str))
```

```
let
	·
		str "Hello, world!"
	string-upcase
		str
```

---

### Wrapper `·` — Racket wrapper paren around bracket

```lisp
(for/list ([i (in-range 5)]) (* i i))
```

```
for/list
	·
		[i (in-range 5)]
	*
		i
		i
```

---

### Zero-argument function calls

`(print)` is a function call with no arguments. The `·` preserves
the wrapping `()` — without it, `print` would be a bare atom.

```lisp
(begin (setup) (run) (cleanup))
```

```
begin
	·
		setup
	·
		run
	·
		cleanup
```

---

### Brackets — Racket style

Multiple brackets stay on one line.

```lisp
(let ([x 1] [y 2]) (+ x y))
```

```
let
	[x 1] [y 2]
	+
		x
		y
```

---

### Brackets with sub-expressions

Brackets containing nested expressions also render inline.

```lisp
(cond [(< 5 3) "Menor"] [(= 5 3) "Igual"] [else "Mayor"])
```

```
cond
	[(< 5 3) "Menor"]
	[(= 5 3) "Igual"]
	[else "Mayor"]
```

---

### Quoted expressions

Quote + parenthesized expression is treated as one opaque token.

```lisp
(write '(1 2 3))
```

```
write
	'(1 2 3)
```

```lisp
(list '(1 (2 3) 4) 'x)
```

```
list
	'(1 (2 3) 4)
	'x
```

---

### Comments

Comments are preserved in the indented form, attached to the same
line they appear on. They are stripped when converting back to
parenthesized form (because `;` comments out the rest of the line
in LISP, which breaks single-line output).

```lisp
(if (< 5 10) ; check
    "Menor"
    "Mayor")
```

```
if
	<   ; check
		5
		10
	"Menor"
	"Mayor"
```

---

### Multiple top-level expressions

```lisp
(define (f x) (+ x 1)) (f 5)
```

```
define
	f
		x
	+
		x
		1
f
	5
```

---

## Serialization rules (indented to parenthesized)

| Line type | Has children? | Result |
|-----------|:---:|--------|
| `·` | yes | `(children...)` |
| `·` | no | `()` |
| `[x 1]` (single bracket) | no | `[x 1]` (passthrough) |
| `atom` (single token) | no | `atom` (bare) |
| `a b c` (multiple tokens) | no | `(a b c)` |
| `pred args...` | yes | `(pred args... children...)` |

## Known limitations

1. **Comments** — preserved in indented form, stripped on reconversion
   to parenthesized.

2. **Reader macros** — only `'` (quote) is merged as an opaque prefix.
   Other macros (`` ` ``, `,`, `,@`, `#'`, `#(`) are treated as
   separate atoms.

3. **Inline sub-expressions** — `(pred arg (sub x) arg2)` forces
   `(sub x)` onto its own indented line.
