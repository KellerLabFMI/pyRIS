"""Shaders written in Python: translate() turns such a file into GLSL, the language that graphics cards take.

It happens once, when the picture begins. The graphics card then gets the same program as from a shader written in GLSL, and no Python runs for
the pixels.

The file is ordinary Python, of which only this can be translated:
    size: vec2                      a value that the program sets for each picture (uniform)
    PI: float = 3.14                a constant
    def f(a: float) -> vec2:        a function. It can use only those above it. main() works out the pixel, whose place is gl_FragCoord
    x: float = 1.0                  a new variable needs its type. After that: x = 2.0, x += 2.0
    if, elif, else, return, continue, break, for i in range(4)
    a if b else c, and, or, not, a < b < c, (vec2(0.0, 1.0), vec2(1.0, 0.0))[i], + - * /, v.xy, v[0]
Whole numbers and fractions are different things for a graphics card: 1.0, not 1, where it is not a count. Everything else raises an error that names
the line. Each line of the GLSL has the number of the line of Python that it comes from, so the lines in a message of the graphics driver fit too.

Below are the names that such a file can import, so that editors know them. They do nothing in Python.
"""

from __future__ import annotations

import ast

OPERATORS = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/", ast.USub: "-", ast.Not: "!", ast.And: "&&", ast.Or: "||", ast.Eq: "==",
             ast.NotEq: "!=", ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">="}


def translate(text: str, name: str = "the shader", browser: bool = False) -> str:
    """The GLSL of a fragment shader for OpenGL 3.3, or for a browser (WebGL 2, as in a headset), from the text of a file of Python. SyntaxError names what cannot be translated."""
    return _Translation(name, browser).file(ast.parse(text, name))


class _Translation:
    def __init__(self, name: str, browser: bool = False):
        self.name = name
        self.lines = ["#version 300 es", "precision highp float; precision highp int; precision highp sampler2DArray; out vec4 colour;"] if browser else ["#version 330", "out vec4 colour;"]

    def refuse(self, node, why: str):
        raise SyntaxError(f"{why} ({self.name}, line {node.lineno})")

    def put(self, node, text: str) -> None:
        """On the line that the node has in the file of Python."""
        self.lines += [""] * (node.lineno - len(self.lines))
        self.lines[-1] += text + " "

    def file(self, tree) -> str:
        for i, node in enumerate(tree.body):
            match node:
                case ast.Expr(value=ast.Constant(value=str())) if i == 0:
                    if node.end_lineno < 2:
                        self.refuse(node, "The text at the top needs two lines or more")
                case ast.ImportFrom():
                    pass
                case ast.AnnAssign(target=ast.Name(id=name), value=None):
                    self.put(node, f"uniform {self.type(node.annotation)} {name};")
                case ast.AnnAssign(target=ast.Name(id=name), value=value):
                    self.put(node, f"const {self.type(node.annotation)} {name} = {self.value(value)};")
                case ast.FunctionDef(name=name, args=a, returns=returns) if not (a.vararg or a.kwarg or a.kwonlyargs or a.posonlyargs or a.defaults
                                                                                or node.decorator_list):
                    main = name == "main"  # it returns the colour of the pixel
                    self.put(node, f"{self.type(returns, node)} {'_main' if main else name}({', '.join(f'{self.type(x.annotation, x)} {x.arg}' for x in a.args)}) {{")
                    self.block(node.body)
                    self.lines[-1] += "}" + (" void main() { colour = _main(); }" if main else "")
                case _:
                    self.refuse(node, "Only values, constants and simple functions can stand here")
        return "\n".join(self.lines) + "\n"

    def type(self, node, at=None) -> str:
        if not isinstance(node, ast.Name):
            self.refuse(node or at, "A type is missing, or is not a simple one")
        return node.id

    def block(self, body) -> None:
        for i, node in enumerate(body):
            if not (i == 0 and isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)):
                self.statement(node)

    def statement(self, node, before: str = "") -> None:
        v = self.value
        match node:
            case ast.AnnAssign(target=ast.Name(id=name), value=value) if value:
                self.put(node, f"{self.type(node.annotation)} {name} = {v(value)};")
            case ast.Assign(targets=[target]):
                self.put(node, f"{v(target)} = {v(node.value)};")
            case ast.AugAssign():
                self.put(node, f"{v(node.target)} {self.operator(node.op, node)}= {v(node.value)};")
            case ast.Return(value=value) if value:
                self.put(node, f"return {v(value)};")
            case ast.Continue():
                self.put(node, "continue;")
            case ast.Break():
                self.put(node, "break;")
            case ast.If():
                self.put(node, f"{before}if ({v(node.test)}) {{")
                self.block(node.body)
                self.lines[-1] += "} "
                if len(node.orelse) == 1 and isinstance(node.orelse[0], ast.If):
                    self.statement(node.orelse[0], "else ")
                elif node.orelse:
                    self.lines[-1] += "else { "
                    self.block(node.orelse)
                    self.lines[-1] += "} "
            case ast.For(target=ast.Name(id=name), iter=ast.Call(func=ast.Name(id="range"), args=[end]), orelse=[]):
                self.put(node, f"for (int {name} = 0; {name} < {v(end)}; {name}++) {{")
                self.block(node.body)
                self.lines[-1] += "} "
            case _:
                self.refuse(node, f"This cannot be translated for the graphics card: {ast.unparse(node).splitlines()[0]}")

    def operator(self, op, node) -> str:
        if type(op) not in OPERATORS:
            self.refuse(node, f"This cannot be translated for the graphics card: {ast.unparse(node)}")
        return OPERATORS[type(op)]

    def value(self, node) -> str:
        v = self.value
        match node:
            case ast.Constant(value=bool() as x):
                return str(x).lower()
            case ast.Constant(value=int() | float() as x):
                return repr(x)
            case ast.Name(id=name):
                return name
            case ast.Attribute(value=x, attr=name):
                return f"{v(x)}.{name}"
            case ast.Subscript(value=x, slice=i) if not isinstance(i, (ast.Slice, ast.Tuple)):
                return f"{v(x)}[{v(i)}]"
            case ast.Tuple(elts=[ast.Call(func=ast.Name(id=kind)), *_] as all_):
                return f"{kind}[{len(all_)}]({', '.join(map(v, all_))})"
            case ast.Call(func=ast.Name(id=name), args=args, keywords=[]):
                return f"{name}({', '.join(map(v, args))})"
            case ast.UnaryOp(op=op, operand=x):
                return f"({self.operator(op, node)}{v(x)})"
            case ast.BinOp(left=a, op=op, right=b):
                return f"({v(a)} {self.operator(op, node)} {v(b)})"
            case ast.BoolOp(op=op, values=all_):
                return f"({f' {self.operator(op, node)} '.join(map(v, all_))})"
            case ast.Compare(left=a, ops=ops, comparators=others):
                sides = [a, *others]
                return "(" + " && ".join(f"{v(x)} {self.operator(op, node)} {v(y)}" for x, op, y in zip(sides, ops, others)) + ")"
            case ast.IfExp(test=test, body=a, orelse=b):
                return f"({v(test)} ? {v(a)} : {v(b)})"
        self.refuse(node, f"This cannot be translated for the graphics card: {ast.unparse(node)}")


class _Name:
    """Stands for a type or a function of the graphics card."""

    def __init__(self, *_):
        pass

    def __getattr__(self, name):
        return self

    def __call__(self, *_):
        return self


class vec2(_Name): pass
class vec3(_Name): pass
class vec4(_Name): pass
class mat2(_Name): pass
class mat3(_Name): pass
class sampler2D(_Name): pass
class sampler2DArray(_Name): pass


gl_FragCoord = vec4()  # place of the pixel, from the lower left corner
radians = sin = cos = tan = asin = atan = floor = fract = mod = clamp = mix = length = dot = cross = log2 = sqrt = pow = min = max = normalize = _Name()
textureSize = textureLod = _Name()
