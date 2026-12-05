import re
from dataclasses import dataclass, field
from typing import Any, Iterator, Optional


@dataclass(frozen=True)
class Token:
    type: str
    value: str
    line: int
    col: int


class LexerError(RuntimeError):
    """Raised when the lexer encounters an unexpected character."""


class Lexer:
    """Regex-based lexer for the custom DSL."""

    def __init__(self, *, case_insensitive: bool = False) -> None:
        """Create a lexer instance."""
        self.case_insensitive = case_insensitive

        self.datatypes = {"score", "value", "player", "state"}
        self.keywords = {
            "check",
            "fallback",
            "loop",
            "iterate",
            "read",
            "display",
            "end",
            "start",
        }
        self.bools = {"true", "false"}

        # Order matters: longer and more specific patterns come first.
        token_spec = [
            ("NEWLINE", r"\n"),
            ("SKIP", r"[ \t\r\f\v]+"),
            ("COMMENT_LINE", r"//[^\n]*"),
            ("COMMENT_BLOCK", r"/\*[\s\S]*?\*/"),
            ("DIRECTIVE", r"\#[\s]*[A-Za-z_]\w*"),
            ("STRING", r"\"(?:\\.|[^\"\\])*\""),
            ("FLOAT", r"(?:\d+\.\d*|\.\d+)(?:[eE][+-]?\d+)?|\d+(?:[eE][+-]?\d+)"),
            ("INT", r"\d+"),
            ("OP", r"==|!=|>=|<=|\+\+|--|\+=|-=|\*=|/=|&&|\|\||[=+\-*/<>!%]"),
            ("PUNC", r"[()\[\]{}$;,\.]"),
            ("ID", r"[A-Za-z_]\w*"),
            ("MISMATCH", r"."),
        ]

        self.master = re.compile(
            "|".join(f"(?P<{name}>{pattern})" for name, pattern in token_spec),
            re.MULTILINE,
        )

    def _norm(self, s: str) -> str:
        """Normalize a string for vocabulary lookups."""
        return s.lower() if self.case_insensitive else s

    def tokenize(self, code: object) -> Iterator[Token]:
        """Yield tokens from source code."""
        if not isinstance(code, str):
            raise TypeError(f"code must be str, got {type(code)!r}")

        line = 1
        line_start_index = 0

        for mo in self.master.finditer(code):
            kind = mo.lastgroup
            value = mo.group()
            start = mo.start()

            col = start - line_start_index + 1

            if kind == "NEWLINE":
                line += 1
                line_start_index = mo.end()
                continue

            if kind in ("SKIP", "COMMENT_LINE"):
                continue

            if kind == "COMMENT_BLOCK":
                # Count newlines inside block comments to keep positions correct.
                newlines = value.count("\n")
                if newlines:
                    line += newlines
                    line_start_index = mo.end() - (len(value) - value.rfind("\n") - 1)
                continue

            if kind == "MISMATCH":
                raise LexerError(
                    f"Error: unexpected character '{value}' at line {line}, column {col}"
                )

            if kind == "ID":
                v = self._norm(value)
                if v in self.bools:
                    kind = "BOOL"
                elif v in self.datatypes:
                    kind = "DATATYPE"
                elif v in self.keywords:
                    kind = "KEYWORD"

            if kind == "DIRECTIVE":
                if re.sub(r"\s+", "", self._norm(value)) == "#import":
                    kind = "IMPORT"

            yield Token(kind, value, line, col)


# -------------------- Parser + AST --------------------


class ParseError(SyntaxError):
    """Raised when the parser encounters invalid syntax."""


@dataclass
class Program:
    imports: list["ImportStmt"] = field(default_factory=list)
    functions: list["FunctionDecl"] = field(default_factory=list)


@dataclass
class ImportStmt:
    target: str


@dataclass
class TypeNode:
    name: str


@dataclass
class Param:
    type_node: TypeNode
    name: str


@dataclass
class Block:
    statements: list["Stmt"] = field(default_factory=list)


class Stmt:
    pass


@dataclass
class FunctionDecl:
    return_type: TypeNode
    name: str
    params: list[Param]
    body: Block


@dataclass
class DeclarationStmt(Stmt):
    type_node: TypeNode
    name: str
    initializer: Optional["Expr"] = None
    array_size: Optional["NumberExpr"] = None


@dataclass
class AssignmentStmt(Stmt):
    target: "Expr"  # IdentifierExpr | ArrayAccessExpr
    value: "Expr"


@dataclass
class IfStmt(Stmt):
    condition: "Expr"
    then_block: Block
    else_block: Optional[Block]


@dataclass
class WhileStmt(Stmt):
    condition: "Expr"
    body: Block


@dataclass
class ForInit:
    kind: str  # decl|assign
    type_node: Optional[TypeNode]
    name: str
    value: "Expr"


@dataclass
class ForUpdate:
    kind: str  # assign|incdec
    name: str
    value: Optional["Expr"] = None
    op: Optional[str] = None


@dataclass
class ForStmt(Stmt):
    init: ForInit
    condition: "Expr"
    update: ForUpdate
    body: Block


@dataclass
class ReturnStmt(Stmt):
    value: "Expr"


@dataclass
class IOStmt(Stmt):
    op: str  # display|read
    argument: "Expr"


@dataclass
class ExprStmt(Stmt):
    expr: "Expr"


class Expr:
    pass


@dataclass
class IdentifierExpr(Expr):
    name: str


@dataclass
class NumberExpr(Expr):
    value: str


@dataclass
class StringExpr(Expr):
    value: str


@dataclass
class BoolExpr(Expr):
    value: bool


@dataclass
class UnaryExpr(Expr):
    op: str
    operand: Expr


@dataclass
class BinaryExpr(Expr):
    left: Expr
    op: str
    right: Expr


@dataclass
class FunctionCallExpr(Expr):
    callee: str
    arguments: list[Expr]


@dataclass
class ArrayAccessExpr(Expr):
    array_name: str
    index: Expr


class Parser:
    def __init__(self, tokens: list[Token]) -> None:
        self.tokens = tokens + [Token("EOF", "", tokens[-1].line if tokens else 1, tokens[-1].col if tokens else 1)]
        self.pos = 0

    # ---------- helpers ----------
    def _peek(self) -> Token:
        return self.tokens[self.pos]

    def _peek_next(self) -> Token:
        return self.tokens[self.pos + 1] if self.pos + 1 < len(self.tokens) else self.tokens[-1]

    def _advance(self) -> Token:
        tok = self._peek()
        if self._peek().type != "EOF":
            self.pos += 1
        return tok

    def _check(self, typ: str, value: Optional[str] = None) -> bool:
        tok = self._peek()
        if tok.type != typ:
            return False
        if value is not None and tok.value != value:
            return False
        return True

    def _match(self, typ: str, value: Optional[str] = None) -> bool:
        if self._check(typ, value):
            self._advance()
            return True
        return False

    def _expect(self, typ: str, value: Optional[str], msg: str) -> Token:
        if self._check(typ, value):
            return self._advance()
        self._error(msg)
        raise AssertionError("unreachable")

    def _error(self, msg: str) -> None:
        t = self._peek()
        raise ParseError(f"Parser error at line {t.line}, col {t.col}: {msg}. Found {t.type}('{t.value}')")

    # ---------- grammar ----------
    def parse_program(self) -> Program:
        imports: list[ImportStmt] = []
        while self._match("IMPORT"):
            self._expect("ID", None, "Expected import target identifier after #import")
            target = self.tokens[self.pos - 1].value
            imports.append(ImportStmt(target=target))

        functions: list[FunctionDecl] = []
        while not self._check("EOF"):
            functions.append(self.parse_function())
        return Program(imports=imports, functions=functions)

    def parse_function(self) -> FunctionDecl:
        ret = self.parse_type()
        name_tok = self._expect_any_identifier_or_start("Expected function name")
        self._expect("PUNC", "(", "Expected '(' after function name")
        params = self.parse_params()
        self._expect("PUNC", ")", "Expected ')' after params")
        body = self.parse_block()
        return FunctionDecl(return_type=ret, name=name_tok.value, params=params, body=body)

    def parse_params(self) -> list[Param]:
        if self._check("PUNC", ")"):
            return []
        items = [self.parse_param()]
        while self._match("PUNC", ","):
            items.append(self.parse_param())
        return items

    def parse_param(self) -> Param:
        t = self.parse_type()
        name = self._expect("ID", None, "Expected parameter name").value
        return Param(type_node=t, name=name)

    def parse_type(self) -> TypeNode:
        tok = self._expect("DATATYPE", None, "Expected datatype (score|value|player|state)")
        return TypeNode(tok.value)

    def parse_block(self) -> Block:
        self._expect("PUNC", "{", "Expected '{' to start block")
        stmts: list[Stmt] = []
        while not self._check("PUNC", "}"):
            if self._check("EOF"):
                self._error("Unterminated block (missing '}')")
            stmts.append(self.parse_statement())
        self._expect("PUNC", "}", "Expected '}' to close block")
        return Block(stmts)

    def parse_statement(self) -> Stmt:
        if self._check("DATATYPE"):
            return self.parse_declaration()
        if self._check("KEYWORD", "check"):
            return self.parse_if_stmt()
        if self._check("KEYWORD", "loop"):
            return self.parse_while_stmt()
        if self._check("KEYWORD", "iterate"):
            return self.parse_for_stmt()
        if self._check("KEYWORD", "end"):
            return self.parse_return_stmt()
        if self._check("KEYWORD", "display") or self._check("KEYWORD", "read"):
            return self.parse_io_stmt()
        if self._check("ID"):
            if self._peek_next().type == "PUNC" and self._peek_next().value == "(":
                call = self.parse_function_call()
                self._expect("PUNC", ";", "Expected ';' after function call")
                return ExprStmt(call)
            return self.parse_assignment()
        self._error("Invalid statement")
        raise AssertionError("unreachable")

    def parse_declaration(self) -> DeclarationStmt:
        dtype = self.parse_type()
        ident = self._expect("ID", None, "Expected identifier in declaration").value
        if self._match("PUNC", ";"):
            return DeclarationStmt(dtype, ident)
        if self._match("OP", "="):
            init = self.parse_expression()
            self._expect("PUNC", ";", "Expected ';' after declaration initializer")
            return DeclarationStmt(dtype, ident, initializer=init)
        if self._match("PUNC", "["):
            size = self.parse_number()
            self._expect("PUNC", "]", "Expected ']' after array size")
            self._expect("PUNC", ";", "Expected ';' after array declaration")
            return DeclarationStmt(dtype, ident, array_size=size)
        self._error("Expected ';', '=' or '[' after declaration identifier")
        raise AssertionError("unreachable")

    def parse_assignment(self) -> AssignmentStmt:
        if self._check("ID") and self._peek_next().type == "PUNC" and self._peek_next().value == "[":
            target: Expr = self.parse_array_access()
        else:
            target = IdentifierExpr(self._expect("ID", None, "Expected identifier").value)

        op_tok = self._expect("OP", None, "Expected assignment operator")
        if op_tok.value not in {"=", "+=", "-=", "*=", "/="}:
            self._error("Expected assignment operator (=, +=, -=, *=, /=)")
        value = self.parse_expression()
        self._expect("PUNC", ";", "Expected ';' after assignment")

        # Normalize compound assignments: a += x -> a = a + x
        if op_tok.value != "=":
            op_map = {"+=": "+", "-=": "-", "*=": "*", "/=": "/"}
            value = BinaryExpr(left=target, op=op_map[op_tok.value], right=value)
        return AssignmentStmt(target=target, value=value)

    def parse_io_stmt(self) -> IOStmt:
        if self._match("KEYWORD", "display"):
            arg = self.parse_expression()
            self._expect("PUNC", ";", "Expected ';' after display")
            return IOStmt("display", arg)
        self._expect("KEYWORD", "read", "Expected read/display statement")
        ident = IdentifierExpr(self._expect("ID", None, "Expected identifier after read").value)
        self._expect("PUNC", ";", "Expected ';' after read")
        return IOStmt("read", ident)

    def parse_if_stmt(self) -> IfStmt:
        self._expect("KEYWORD", "check", "Expected 'check'")
        self._expect("PUNC", "(", "Expected '(' after check")
        cond = self.parse_expression()
        self._expect("PUNC", ")", "Expected ')' after condition")
        then_block = self.parse_block()
        else_block = self.parse_block() if self._match("KEYWORD", "fallback") else None
        return IfStmt(cond, then_block, else_block)

    def parse_while_stmt(self) -> WhileStmt:
        self._expect("KEYWORD", "loop", "Expected 'loop'")
        self._expect("PUNC", "(", "Expected '(' after loop")
        cond = self.parse_expression()
        self._expect("PUNC", ")", "Expected ')' after condition")
        body = self.parse_block()
        return WhileStmt(cond, body)

    def parse_for_stmt(self) -> ForStmt:
        self._expect("KEYWORD", "iterate", "Expected 'iterate'")
        self._expect("PUNC", "(", "Expected '(' after iterate")
        init = self.parse_for_init()
        self._expect("PUNC", ";", "Expected ';' after for-init")
        cond = self.parse_expression()
        self._expect("PUNC", ";", "Expected ';' after for-condition")
        update = self.parse_for_update()
        self._expect("PUNC", ")", "Expected ')' after for-update")
        body = self.parse_block()
        return ForStmt(init, cond, update, body)

    def parse_for_init(self) -> ForInit:
        if self._check("DATATYPE"):
            t = self.parse_type()
            name = self._expect("ID", None, "Expected identifier in for declaration").value
            self._expect("OP", "=", "Expected '=' in for declaration")
            value = self.parse_expression()
            return ForInit(kind="decl", type_node=t, name=name, value=value)
        assign = self.parse_assignment_no_semicolon()
        return ForInit(kind="assign", type_node=None, name=assign.name, value=assign.value)

    def parse_for_update(self) -> ForUpdate:
        ident = self._expect("ID", None, "Expected identifier in for update").value
        if self._match("OP", "++"):
            return ForUpdate(kind="incdec", name=ident, op="++")
        if self._match("OP", "--"):
            return ForUpdate(kind="incdec", name=ident, op="--")
        self._expect("OP", "=", "Expected '=', '++', or '--' in for update")
        value = self.parse_expression()
        return ForUpdate(kind="assign", name=ident, value=value)

    def parse_assignment_no_semicolon(self) -> AssignmentStmt:
        name = self._expect("ID", None, "Expected identifier in assignment").value
        self._expect("OP", "=", "Expected '=' in assignment")
        value = self.parse_expression()
        return AssignmentStmt(target=IdentifierExpr(name), value=value)

    def parse_return_stmt(self) -> ReturnStmt:
        self._expect("KEYWORD", "end", "Expected 'end'")
        value = self.parse_expression()
        self._expect("PUNC", ";", "Expected ';' after return")
        return ReturnStmt(value)

    def parse_function_call(self) -> FunctionCallExpr:
        name = self._expect("ID", None, "Expected function identifier").value
        self._expect("PUNC", "(", "Expected '(' after function identifier")
        args = self.parse_arguments()
        self._expect("PUNC", ")", "Expected ')' after arguments")
        return FunctionCallExpr(name, args)

    def parse_arguments(self) -> list[Expr]:
        if self._check("PUNC", ")"):
            return []
        args = [self.parse_expression()]
        while self._match("PUNC", ","):
            args.append(self.parse_expression())
        return args

    def parse_array_access(self) -> ArrayAccessExpr:
        name = self._expect("ID", None, "Expected array identifier").value
        self._expect("PUNC", "[", "Expected '[' after array identifier")
        idx = self.parse_expression()
        self._expect("PUNC", "]", "Expected ']' after array index")
        return ArrayAccessExpr(name, idx)

    # ----- expressions with precedence -----
    def parse_expression(self) -> Expr:
        return self.parse_logical_or()

    def parse_logical_or(self) -> Expr:
        expr = self.parse_logical_and()
        while self._match("OP", "||"):
            right = self.parse_logical_and()
            expr = BinaryExpr(expr, "||", right)
        return expr

    def parse_logical_and(self) -> Expr:
        expr = self.parse_equality()
        while self._match("OP", "&&"):
            right = self.parse_equality()
            expr = BinaryExpr(expr, "&&", right)
        return expr

    def parse_equality(self) -> Expr:
        expr = self.parse_relational()
        while self._check("OP") and self._peek().value in ("==", "!="):
            op = self._advance().value
            right = self.parse_relational()
            expr = BinaryExpr(expr, op, right)
        return expr

    def parse_relational(self) -> Expr:
        expr = self.parse_arith()
        while self._check("OP") and self._peek().value in ("<", ">", "<=", ">="):
            op = self._advance().value
            right = self.parse_arith()
            expr = BinaryExpr(expr, op, right)
        return expr

    def parse_arith(self) -> Expr:
        expr = self.parse_term()
        while self._check("OP") and self._peek().value in ("+", "-"):
            op = self._advance().value
            right = self.parse_term()
            expr = BinaryExpr(expr, op, right)
        return expr

    def parse_term(self) -> Expr:
        expr = self.parse_unary()
        while self._check("OP") and self._peek().value in ("*", "/"):
            op = self._advance().value
            right = self.parse_unary()
            expr = BinaryExpr(expr, op, right)
        return expr

    def parse_unary(self) -> Expr:
        if self._check("OP") and self._peek().value in ("!", "+", "-"):
            op = self._advance().value
            return UnaryExpr(op, self.parse_unary())
        return self.parse_primary()

    def parse_primary(self) -> Expr:
        if self._match("INT") or self._match("FLOAT"):
            return NumberExpr(self.tokens[self.pos - 1].value)
        if self._match("STRING"):
            return StringExpr(self.tokens[self.pos - 1].value)
        if self._match("BOOL"):
            return BoolExpr(self.tokens[self.pos - 1].value.lower() == "true")
        if self._match("PUNC", "("):
            expr = self.parse_expression()
            self._expect("PUNC", ")", "Expected ')' after expression")
            return expr
        if self._check("ID") and self._peek_next().type == "PUNC" and self._peek_next().value == "(":
            return self.parse_function_call()
        if self._check("ID") and self._peek_next().type == "PUNC" and self._peek_next().value == "[":
            return self.parse_array_access()
        if self._match("ID"):
            return IdentifierExpr(self.tokens[self.pos - 1].value)
        self._error("Expected primary expression")
        raise AssertionError("unreachable")

    def parse_number(self) -> NumberExpr:
        if self._match("INT") or self._match("FLOAT"):
            return NumberExpr(self.tokens[self.pos - 1].value)
        self._error("Expected number literal")
        raise AssertionError("unreachable")

    def _expect_any_identifier_or_start(self, msg: str) -> Token:
        if self._check("ID"):
            return self._advance()
        if self._check("KEYWORD", "start"):
            return self._advance()
        self._error(msg)
        raise AssertionError("unreachable")


def pretty_ast(node: Any, indent: int = 0) -> str:
    pad = "  " * indent
    if node is None:
        return f"{pad}None"
    if isinstance(node, list):
        if not node:
            return f"{pad}[]"
        lines = [f"{pad}["]
        for item in node:
            lines.append(pretty_ast(item, indent + 1) + ",")
        lines.append(f"{pad}]")
        return "\n".join(lines)
    if hasattr(node, "__dataclass_fields__"):
        lines = [f"{pad}{node.__class__.__name__}("]
        for name in node.__dataclass_fields__:
            lines.append(f"{'  ' * (indent + 1)}{name}=")
            lines.append(pretty_ast(getattr(node, name), indent + 2) + ",")
        lines.append(f"{pad})")
        return "\n".join(lines)
    return f"{pad}{repr(node)}"


def parse_gamescript(code: str, *, case_insensitive: bool = False) -> Program:
    lexer = Lexer(case_insensitive=case_insensitive)
    tokens = list(lexer.tokenize(code))
    parser = Parser(tokens)
    return parser.parse_program()

# -------------------- Semantic Analyzer --------------------

class SemanticError(Exception):
    pass


class SemanticAnalyzer:
    def __init__(self):
        # Scope stack: index 0 is the global scope.
        self.scopes = [{}]
        self.errors = []

    def error(self, msg):
        self.errors.append(msg)

    def enter_scope(self):
        self.scopes.append({})

    def exit_scope(self):
        # Keep the global scope alive.
        if len(self.scopes) > 1:
            self.scopes.pop()

    def current_scope(self):
        return self.scopes[-1]

    def lookup(self, name):
        # Search from innermost scope back to global scope.
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        return None

    # entry point
    def analyze(self, program: Program):
        for func in program.functions:
            self.visit_function(func)

        return self.errors

    # ---------------- Functions ----------------
    def visit_function(self, func: FunctionDecl):
        self.enter_scope()

        # parameters
        for param in func.params:
            name = param.name
            dtype = param.type_node.name

            if name in self.current_scope():
                self.error(f"Parameter '{name}' already declared")
            else:
                self.current_scope()[name] = dtype

        # body
        for stmt in func.body.statements:
            self.visit_statement(stmt)
        self.exit_scope()

    # ---------------- Statements ----------------
    def visit_statement(self, stmt):

        # Declaration
        if isinstance(stmt, DeclarationStmt):
            name = stmt.name
            dtype = stmt.type_node.name

            if name in self.current_scope():
                self.error(f"Variable '{name}' already declared")
            else:
                self.current_scope()[name] = dtype

            if stmt.initializer:
                expr_type = self.visit_expr(stmt.initializer)
                if expr_type and expr_type != dtype:
                    self.error(f"Type mismatch in initialization of '{name}'")

        # Assignment
        elif isinstance(stmt, AssignmentStmt):
            if isinstance(stmt.target, IdentifierExpr):
                name = stmt.target.name

                var_type = self.lookup(name)
                if var_type is None:
                    self.error(f"Variable '{name}' not declared")
                    return

                value_type = self.visit_expr(stmt.value)

                if value_type and var_type != value_type:
                    self.error(f"Type mismatch in assignment to '{name}'")
            elif isinstance(stmt.target, ArrayAccessExpr):
                name = stmt.target.array_name
                var_type = self.lookup(name)
                if var_type is None:
                    self.error(f"Array '{name}' not declared")
                    return
                self.visit_expr(stmt.target.index)
                value_type = self.visit_expr(stmt.value)
                if value_type and var_type != value_type:
                    self.error(f"Type mismatch in assignment to '{name}'")

        # If
        elif isinstance(stmt, IfStmt):
            cond_type = self.visit_expr(stmt.condition)
            if cond_type != "state":
                self.error("Condition in 'check' must be boolean")

            self.enter_scope()
            for s in stmt.then_block.statements:
                self.visit_statement(s)
            self.exit_scope()

            if stmt.else_block:
                self.enter_scope()
                for s in stmt.else_block.statements:
                    self.visit_statement(s)
                self.exit_scope()

        # While
        elif isinstance(stmt, WhileStmt):
            cond_type = self.visit_expr(stmt.condition)
            if cond_type != "state":
                self.error("Condition in 'loop' must be boolean")

            self.enter_scope()
            for s in stmt.body.statements:
                self.visit_statement(s)
            self.exit_scope()

        # For
        elif isinstance(stmt, ForStmt):
            self.enter_scope()

            if stmt.init.kind == "decl":
                if stmt.init.name in self.current_scope():
                    self.error(f"Variable '{stmt.init.name}' already declared")
                else:
                    self.current_scope()[stmt.init.name] = stmt.init.type_node.name
                init_type = self.visit_expr(stmt.init.value)
                if init_type and init_type != stmt.init.type_node.name:
                    self.error(f"Type mismatch in initialization of '{stmt.init.name}'")
            else:
                var_type = self.lookup(stmt.init.name)
                if var_type is None:
                    self.error(f"Variable '{stmt.init.name}' not declared")
                else:
                    value_type = self.visit_expr(stmt.init.value)
                    if value_type and var_type != value_type:
                        self.error(f"Type mismatch in assignment to '{stmt.init.name}'")

            cond_type = self.visit_expr(stmt.condition)
            if cond_type != "state":
                self.error("Condition in 'iterate' must be boolean")

            if stmt.update.kind == "assign":
                var_type = self.lookup(stmt.update.name)
                if var_type is None:
                    self.error(f"Variable '{stmt.update.name}' not declared")
                else:
                    value_type = self.visit_expr(stmt.update.value)
                    if value_type and var_type != value_type:
                        self.error(f"Type mismatch in assignment to '{stmt.update.name}'")
            else:
                if self.lookup(stmt.update.name) is None:
                    self.error(f"Variable '{stmt.update.name}' not declared")

            for s in stmt.body.statements:
                self.visit_statement(s)
            self.exit_scope()

        # IO
        elif isinstance(stmt, IOStmt):
            self.visit_expr(stmt.argument)

        # Return
        elif isinstance(stmt, ReturnStmt):
            self.visit_expr(stmt.value)

        # Expression statement
        elif isinstance(stmt, ExprStmt):
            self.visit_expr(stmt.expr)

    # ---------------- Expressions ----------------
    def visit_expr(self, expr):

        if isinstance(expr, NumberExpr):
            return "score"

        if isinstance(expr, StringExpr):
            return "player"

        if isinstance(expr, BoolExpr):
            return "state"

        if isinstance(expr, IdentifierExpr):
            name = expr.name
            dtype = self.lookup(name)
            if dtype is None:
                self.error(f"Variable '{name}' not declared")
                return None
            return dtype

        if isinstance(expr, BinaryExpr):
            left = self.visit_expr(expr.left)
            right = self.visit_expr(expr.right)

            if left != right:
                self.error("Type mismatch in expression")

            # logical operators → boolean
            if expr.op in ["&&", "||", "==", "!=", "<", ">", "<=", ">="]:
                return "state"

            return left

        if isinstance(expr, UnaryExpr):
            return self.visit_expr(expr.operand)

        if isinstance(expr, FunctionCallExpr):
            for arg in expr.arguments:
                self.visit_expr(arg)
            return None

        if isinstance(expr, ArrayAccessExpr):
            name = expr.array_name
            dtype = self.lookup(name)
            if dtype is None:
                self.error(f"Array '{name}' not declared")
                return None
            self.visit_expr(expr.index)
            return dtype

        return None
if __name__ == "__main__":
    file = open('input.txt' , 'r')
    game_code = file.read()
    file.close()

    lx = Lexer(case_insensitive=False)
    print(f"{'Type':<15} | {'Value':<20} | Line:Col")
    print("-" * 60)
    tokens = list(lx.tokenize(game_code))
    for t in tokens:
        print(f"{t.type:<15} | {t.value:<20} | {t.line}:{t.col}")

    print("\n" + "=" * 60)
    print("AST")
    print("=" * 60)
    ast = Parser(tokens).parse_program()
    print(pretty_ast(ast))
# -------------------- Semantic Run --------------------
analyzer = SemanticAnalyzer()
errors = analyzer.analyze(ast)

print("\n" + "=" * 60)
print("Semantic Errors")
print("=" * 60)

if not errors:
    print("No semantic errors")
else:
    for e in errors:
        print(e)