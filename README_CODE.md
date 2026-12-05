# Lexer Code Guide

This document explains how the lexer in `app.py` works internally.

## File Structure

The file has four main parts:

1. Imports
2. Token container
3. Custom lexer error
4. The `Lexer` class and a small demo in `__main__`

## Core Classes

### `Token`

`Token` is a frozen dataclass with four fields:

- `type`: token category such as `INT`, `STRING`, or `KEYWORD`
- `value`: the exact matched text from the source code
- `line`: 1-based line number
- `col`: 1-based column number

Because it is frozen, token objects are immutable after creation.

### `LexerError`

`LexerError` is raised when the lexer meets a character that does not match any token rule.

## How `Lexer` Works

### 1. Constructor

The constructor stores a `case_insensitive` flag and defines three vocabularies:

- `self.datatypes`
- `self.keywords`
- `self.bools`

These sets are used after identifier matching to convert ordinary identifiers into reserved token types.

### 2. Token Specification

The `token_spec` list is the heart of the lexer. Each entry is a pair:

```python
("TOKEN_NAME", "regex_pattern")
```

The order matters:

- More specific patterns must come before broader ones
- For example, float must come before int
- Multi-character operators must come before single-character ones
- `MISMATCH` must always come last

### 3. Master Regex

The constructor combines all token patterns into one big regular expression using named groups:

```python
(?P<NEWLINE>\n)|(?P<SKIP>[ \t\r\f\v]+)|...
```

This allows the lexer to:

- Match tokens efficiently with one compiled regex
- Know exactly which token type matched by reading `mo.lastgroup`

## Tokenization Flow

The `tokenize()` method processes the input from left to right.

### Step 1: Validate input

It checks that `code` is a string. If not, it raises `TypeError`.

### Step 2: Initialize position tracking

It starts with:

- `line = 1`
- `line_start_index = 0`

These values are used to compute `line` and `col` for every token.

### Step 3: Iterate over regex matches

For each match object:

- `kind = mo.lastgroup` gives the token name
- `value = mo.group()` gives the matched text
- `start = mo.start()` gives the absolute index in the source

Then column is calculated with:

```python
col = start - line_start_index + 1
```

### Step 4: Handle ignored tokens

The lexer does not emit tokens for:

- `NEWLINE`
- `SKIP`
- `COMMENT_LINE`
- `COMMENT_BLOCK`

But it still updates line tracking when needed.

### Step 5: Track multiline block comments

Block comments may span multiple lines. The lexer counts `\n` inside the comment and updates:

- `line`
- `line_start_index`

This keeps the position of later tokens correct.

### Step 6: Raise errors for unknown characters

If the token kind is `MISMATCH`, the lexer raises `LexerError` immediately with the unexpected character and its position.

### Step 7: Reclassify identifiers

Identifiers first match as `ID`. Then the lexer checks whether the normalized value belongs to:

- `self.bools` -> `BOOL`
- `self.datatypes` -> `DATATYPE`
- `self.keywords` -> `KEYWORD`

This keeps the regex simple and moves language-specific classification into Python logic.

### Step 8: Reclassify directives

If a token matches `DIRECTIVE` and its normalized value is `#import`, the lexer changes its type to `IMPORT`.

### Step 9: Yield tokens

Finally, the lexer creates and yields:

```python
Token(kind, value, line, col)
```

## Why This Design Is Good

This lexer is clean and maintainable because:

- Token rules are centralized in one list
- Reserved word handling is separate from identifier matching
- Position tracking is built into token generation
- Unexpected input fails early with a clear error
- The lexer can be extended by editing vocabularies or regex patterns

## How To Extend It

You can grow the language by editing `app2.py`.

### Add a keyword

Add the word to `self.keywords`.

### Add a datatype

Add the word to `self.datatypes`.

### Add a new operator

Update the `OP` pattern. If it is multi-character, place it before shorter overlapping operators.

### Add punctuation

Update the `PUNC` pattern.

### Add a new token type

Insert a new `(name, pattern)` pair into `token_spec` in the correct order.

## Current Limitations

The lexer is intentionally simple, so a few things are not handled yet:

- Unterminated block comments are reported only when the trailing text reaches `MISMATCH`
- Unterminated strings are not given a special custom error
- The lexer does not validate grammar such as matching braces or function structure
- The language syntax is defined only lexically, not by a full parser

## Demo Section

The `if __name__ == "__main__":` block provides a small sample program and prints a token table. It is useful for quick manual testing without needing a separate test file.
