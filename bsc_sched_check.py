#!/usr/bin/env python3
# Copyright 2026 The bsc-sched-check Authors
# SPDX-License-Identifier: Apache-2.0
"""bsc-sched-check: check the schedule of a Bluespec (bsc) module against the Verilog bsc generated for it.

bsc lets several rules fire in one clock cycle and promises that the cycle is equivalent to executing the fired rules
(and called methods) one after the other, in the "logical execution order" printed by `bsc -show-schedule`, each
element reading the state left by its predecessors and firing only if its guard holds in that state.  This tool turns
that promise into a bounded model-checking problem over the generated Verilog:

  * <top>_ns.v   the next-state function of the module: same logic, but the state registers are inputs, their
                 X$D_IN / X$EN are outputs, the rule firing decisions WILL_FIRE_RL_r are cut (output WILL_FIRE_RL_r$o =
                 bsc's expression, input WILL_FIRE_RL_r$i = what the rest of the logic sees) and FIFO2 instances are
                 replaced by their next-state function (state in ports);
  * miter.v      for every state S and every input, the hardware H (the module looped back on its own decisions) yields
                 the next state N.  The reference is a chain of copies of the module, one per element of the logical
                 order, each forced to execute only that element (a rule: WILL_FIRE forced to 1; a method: its EN_
                 input), applied only if H fired it, each on the state left by the previous copy.

Assertions (ids usable with --only):
  A:<element>   if H fires the element, its guard (WILL_FIRE_RL_r$o, or RDY_m for a method) holds in the state the
                chain presents to it;
  B:<state>     the final state of the chain equals the next state of H, for every register and FIFO2.

Usage:
  bsc_sched_check.py [options] <top.v> <schedule> <outdir>
      <top.v>      Verilog from `bsc -verilog -keep-fires` for one module
      <schedule>   the .sched file of `bsc -show-schedule`, or a text file with one element name per line
      <outdir>     receives <top>_ns.v, fifo2_ns.v, miter.v and check.sby
  --run            also run SymbiYosys (sby, yices) on the generated files; exit status 0 = all assertions hold
  --tools DIR      directory holding yosys, sby, yices (prepended to PATH)
  --only ID        keep a single assertion (smaller cone of influence)
  --list-parts     print the assertion ids and stop
  --mutate-fire R  self-test: the hardware H is fed WILL_FIRE_RL_R = 1 whatever its guard says (a scheduler that
                   fires rule R too often); the check must then fail
  --version        print the version and exit
Exit status: 0 all assertions hold, 1 an assertion fails, 2 unsupported input or tool error.
"""
import os
import re
import subprocess
import sys

__version__ = "0.1.0"

FIFO2_NS = """// Next-state function of bsc's FIFO2.v (Verilog library): the state (full_reg, empty_reg, data0_reg, data1_reg) is
// given on ports s_* and the next state is produced on ports n_*.  No reset.  As in FIFO2.v, s_full is FULL_N and
// s_empty is EMPTY_N.
`default_nettype none
module FIFO2_ns #(parameter width = 1) (
  input wire [width-1:0] D_IN, input wire ENQ, input wire DEQ, input wire CLR,
  output wire FULL_N, output wire EMPTY_N, output wire [width-1:0] D_OUT,
  input wire s_full, input wire s_empty, input wire [width-1:0] s_data0, input wire [width-1:0] s_data1,
  output wire n_full, output wire n_empty, output wire [width-1:0] n_data0, output wire [width-1:0] n_data1);
  assign FULL_N = s_full;
  assign EMPTY_N = s_empty;
  assign D_OUT = s_data0;
  wire d0di = (ENQ && !s_empty) || (ENQ && DEQ && s_full);
  wire d0d1 = DEQ && !s_full;
  wire d0h  = (!DEQ && !ENQ) || (!DEQ && s_empty) || (!ENQ && s_full);
  wire d1di = ENQ && s_empty;
  assign n_empty = CLR ? 1'b0 : (ENQ && !DEQ) ? 1'b1 : (DEQ && !ENQ) ? !s_full : s_empty;
  assign n_full  = CLR ? 1'b1 : (ENQ && !DEQ) ? !s_empty : (DEQ && !ENQ) ? 1'b1 : s_full;
  assign n_data0 = ({width{d0di}} & D_IN) | ({width{d0d1}} & s_data1) | ({width{d0h}} & s_data0);
  assign n_data1 = d1di ? D_IN : s_data1;
endmodule
"""


class Unsupported(Exception):
    pass


def read_order(path):
    s = open(path, encoding="utf-8").read()
    if "Logical execution order" in s:
        m = re.search(r"Logical execution order:(.*?)\n\s*\n", s, re.S)
        if not m:
            raise Unsupported("no logical execution order terminated by a blank line in " + path)
        return [n.strip() for n in m.group(1).replace("\n", " ").split(",") if n.strip()]
    return [l.strip() for l in s.split("\n") if l.strip() and not l.startswith("#")]


def decls(text):
    """width of every wire / reg (name -> width)"""
    w = {}
    for m in re.finditer(r"^\s*(?:reg|wire)\s*(\[\s*(\d+)\s*:\s*(\d+)\s*\])?\s*([^;]*?);", text, re.M | re.S):
        width = int(m.group(2)) - int(m.group(3)) + 1 if m.group(1) else 1
        for n in m.group(4).replace("\n", " ").split(","):
            n = n.strip()
            if n:
                w[n] = width
    return w


def ports_of(text):
    """(direction, name, width) of every port declared in the module body"""
    res = []
    for m in re.finditer(r"^\s*(input|output)\s*(?:wire\s*)?(\[\s*(\d+)\s*:\s*(\d+)\s*\])?\s*([^;]*?);", text, re.M | re.S):
        width = int(m.group(3)) - int(m.group(4)) + 1 if m.group(2) else 1
        for n in m.group(5).replace("\n", " ").split(","):
            n = n.strip()
            if n:
                res.append((m.group(1), n, width))
    return res


def rng(width):
    return f"[{width - 1}:0] " if width > 1 else ""


def generate(src, sched, out, only=None, list_parts=False, mutate=None):
    text = open(src, encoding="utf-8").read().replace("\r\n", "\n")
    order = read_order(sched)
    mm = re.search(r"^module (\w+)\s*\((.*?)\);", text, re.M | re.S)
    if not mm:
        raise Unsupported("no module header found")
    top = mm.group(1)
    if len(re.findall(r"^module ", text, re.M)) != 1:
        raise Unsupported("the Verilog file must contain exactly one module")
    width = decls(text)
    ports = ports_of(text)
    pnames = [p[1] for p in ports]
    if "CLK" not in pnames or "RST_N" not in pnames:
        raise Unsupported("single clock named CLK and reset named RST_N expected")
    rules = re.findall(r"^  assign WILL_FIRE_RL_([A-Za-z0-9_$]+) =", text, re.M)
    if not rules:
        raise Unsupported("no WILL_FIRE_RL_* signal: compile with `bsc -keep-fires`")
    state = re.findall(r"^  assign ([A-Za-z0-9_$]+?)\$EN =", text, re.M)
    for x in state:
        if not re.search(r"^  reg(\s*\[[^\]]*\])?\s+" + re.escape(x) + r";\n", text, re.M):
            raise Unsupported("'%s$EN' is not the enable of a register of this module (sub-module input?)" % x)

    # only FIFO2 sub-modules are understood
    fifos = []
    for m in re.finditer(r"^  (\w+)\s*(?:#\s*\(.*?\)\s*)?(\w+)\s*\(\s*\.\w+\(", text, re.M | re.S):
        if m.group(1) != "FIFO2":
            raise Unsupported("unsupported sub-module '%s' (instance %s): only registers and FIFO2" % (m.group(1), m.group(2)))
    edits = []
    for m in re.finditer(r"^  FIFO2\s*#\s*\(\s*\.width\(32'd(\d+)\)[^;]*?\)\s*(\w+)\s*\(.*?\);\n", text, re.M | re.S):
        w, n = int(m.group(1)), m.group(2)
        fifos.append((n, w))
        inst = (f"  FIFO2_ns #(.width({w})) {n}(.D_IN({n}$D_IN), .ENQ({n}$ENQ), .DEQ({n}$DEQ), .CLR({n}$CLR), "
                f".D_OUT({n}$D_OUT), .FULL_N({n}$FULL_N), .EMPTY_N({n}$EMPTY_N), .s_full({n}_s_full), "
                f".s_empty({n}_s_empty), .s_data0({n}_s_data0), .s_data1({n}_s_data1), .n_full({n}_n_full), "
                f".n_empty({n}_n_empty), .n_data0({n}_n_data0), .n_data1({n}_n_data1));\n")
        edits.append((m.start(), m.end(), inst))

    # elements of the logical order
    inputs = [p for p in ports if p[0] == "input" and p[1] not in ("CLK", "RST_N")]
    en_ports = [p[1] for p in inputs if p[1].startswith("EN_")]
    elements = []  # (kind, name)
    for n in order:
        key = n.replace(".", "_")
        if key in rules:
            elements.append(("rule", key))
        elif "EN_" + key in en_ports:
            elements.append(("method", key))
        # else: a value method, no effect on the state
    if set(k for t, k in elements if t == "rule") != set(rules):
        raise Unsupported("rules of the schedule differ from those of the Verilog: "
                          + str(set(k for t, k in elements if t == "rule") ^ set(rules)))
    if mutate is not None and mutate not in rules:
        raise Unsupported("--mutate-fire %s: no rule of that name (rules: %s)" % (mutate, ", ".join(rules)))
    missing = set(en_ports) - set("EN_" + k for t, k in elements if t == "method")
    if missing:
        raise Unsupported("methods with an EN port absent from the schedule: " + ", ".join(sorted(missing)))

    # CAN_FIRE aliases: when bsc defines WILL_FIRE_RL_r = CAN_FIRE_RL_r it may use CAN_FIRE_RL_r as the firing signal
    # in the effects; make those uses go through WILL_FIRE_RL_r, which is the signal we cut.
    for r in rules:
        if re.search(r"^  assign WILL_FIRE_RL_" + re.escape(r) + r" = CAN_FIRE_RL_" + re.escape(r) + r" ;", text, re.M):
            pat = re.compile(r"(?<![A-Za-z0-9_$])CAN_FIRE_RL_" + re.escape(r) + r"(?![A-Za-z0-9_$])")
            def fix(m, pat=pat, r=r):
                s = m.group(0)
                if re.match(r"\s*assign (CAN|WILL)_FIRE_RL_" + re.escape(r) + r"\s*=", s):
                    return s
                return pat.sub("WILL_FIRE_RL_" + r, s)
            text = re.sub(r"^  assign .*?;", fix, text, flags=re.M | re.S)

    newports, pdecl = [], []
    # registers -> inputs, X$D_IN, X$EN -> outputs
    for x in state:
        m = re.search(r"^  reg(\s*\[[^\]]*\])?\s+" + re.escape(x) + r";\n", text, re.M)
        edits.append((m.start(), m.end(), ""))
        newports += [x, x + "$D_IN", x + "$EN"]
        pdecl += [f"  input {rng(width[x])}{x};", f"  output {rng(width[x])}{x}$D_IN;", f"  output {x}$EN;"]
    # firing decisions cut
    for r in rules:
        m = re.search(r"^  assign WILL_FIRE_RL_" + re.escape(r) + r" =", text, re.M)
        edits.append((m.start(), m.end(),
                      f"  assign WILL_FIRE_RL_{r} = WILL_FIRE_RL_{r}$i ;\n  assign WILL_FIRE_RL_{r}$o ="))
        newports += [f"WILL_FIRE_RL_{r}$i", f"WILL_FIRE_RL_{r}$o"]
        pdecl += [f"  input WILL_FIRE_RL_{r}$i;", f"  output WILL_FIRE_RL_{r}$o;", f"  wire WILL_FIRE_RL_{r}$o;"]
        if not re.search(r"^  assign CAN_FIRE_RL_" + re.escape(r) + r" =", text, re.M):
            raise Unsupported("CAN_FIRE_RL_%s missing: compile with `bsc -keep-fires`" % r)
        newports.append(f"CAN_FIRE_RL_{r}")
        pdecl.append(f"  output CAN_FIRE_RL_{r};")
    # the register clocking block disappears (a single one in bsc output)
    m = re.search(r"^  always@\(posedge CLK\)\n  begin\n.*?\n  end\n", text, re.M | re.S)
    if not m:
        raise Unsupported("register always block not found")
    edits.append((m.start(), m.end(), ""))
    for n, w in fifos:
        newports += [f"{n}_s_full", f"{n}_s_empty", f"{n}_s_data0", f"{n}_s_data1",
                     f"{n}_n_full", f"{n}_n_empty", f"{n}_n_data0", f"{n}_n_data1"]
        pdecl += [f"  input {n}_s_full, {n}_s_empty;", f"  input {rng(w)}{n}_s_data0, {n}_s_data1;",
                  f"  output {n}_n_full, {n}_n_empty;", f"  output {rng(w)}{n}_n_data0, {n}_n_data1;"]
    hdr = f"module {top}_ns(" + mm.group(2) + (",\n             " if newports else "") + ",\n             ".join(newports) + ");"
    edits.append((mm.start(), mm.end(), hdr + "\n  // ---- next-state function (bsc_sched_check.py) ----\n" + "\n".join(pdecl)))
    for s, e, rep in sorted(edits, key=lambda t: -t[0]):
        text = text[:s] + rep + text[e:]
    ns_text = "`default_nettype none\n" + text

    # ---- the miter ----
    elems = [(x, width[x]) for x in state]
    for n, w in fifos:
        elems += [(f"{n}_s_full", 1), (f"{n}_s_empty", 1), (f"{n}_s_data0", w), (f"{n}_s_data1", w)]
    chain = elements
    L = ["// Scheduler miter generated by bsc_sched_check.py (see the header of the script).", "`default_nettype none",
         "module sched_miter("]
    ins = ["input wire CLK"] + [f"input wire {rng(w)}e_{n}" for _, n, w in inputs]
    ins += [f"input wire {rng(w)}S_{x}" for x, w in elems]
    L.append("  " + ",\n  ".join(ins) + ");")
    rdys = [n for d, n, w in ports if d == "output" and n.startswith("RDY_")]

    def inst(name, st, wf, active_method):
        c = [".CLK(CLK)", ".RST_N(1'b1)"]
        for _, n, w in inputs:
            if n.startswith("EN_"):
                c.append(f".{n}(" + (f"e_{n}" if active_method in (n, "*") else "1'b0") + ")")
            else:
                c.append(f".{n}(e_{n})")
        for d, n, w in ports:
            if d == "output":
                c.append(f".{n}({name}_{n})" if n in rdys else f".{n}()")
        for x, w in elems:
            c.append(f".{x}({st}_{x})")
        for x in state:
            c += [f".{x}$D_IN({name}_{x}_din)", f".{x}$EN({name}_{x}_en)"]
        for r in rules:
            c += [f".WILL_FIRE_RL_{r}$i({wf(r)})", f".WILL_FIRE_RL_{r}$o({name}_wf_{r})", f".CAN_FIRE_RL_{r}({name}_cf_{r})"]
        for n, w in fifos:
            c += [f".{n}_n_full({name}_{n}_n_full)", f".{n}_n_empty({name}_{n}_n_empty)",
                  f".{n}_n_data0({name}_{n}_n_data0)", f".{n}_n_data1({name}_{n}_n_data1)"]
        return f"  {top}_ns {name}(" + ", ".join(c) + ");"

    def decl_outputs(name):
        d = []
        for x in state:
            d += [f"  wire {rng(width[x])}{name}_{x}_din;", f"  wire {name}_{x}_en;"]
        for r in rules:
            d += [f"  wire {name}_wf_{r};", f"  wire {name}_cf_{r};"]
        for n, w in fifos:
            d += [f"  wire {name}_{n}_n_full, {name}_{n}_n_empty;", f"  wire {rng(w)}{name}_{n}_n_data0, {name}_{n}_n_data1;"]
        for n in rdys:
            d.append(f"  wire {name}_{n};")
        return d

    # H: the hardware, looped back on its own decisions (the mutant feeds one rule a constant 1)
    L += decl_outputs("h")
    L.append(inst("h", "S", lambda r: "1'b1" if r == mutate else f"h_wf_{r}", "*"))
    for x in state:
        L.append(f"  wire {rng(width[x])}N_{x} = h_{x}_en ? h_{x}_din : S_{x};")
    for n, w in fifos:
        L += [f"  wire N_{n}_s_full = h_{n}_n_full, N_{n}_s_empty = h_{n}_n_empty;",
              f"  wire {rng(w)}N_{n}_s_data0 = h_{n}_n_data0, N_{n}_s_data1 = h_{n}_n_data1;"]
    L += decl_outputs("q0")
    L.append(inst("q0", "S", lambda q: "1'b0", None))
    prev = "S"
    for i, (kind, name) in enumerate(chain):
        cn = f"c{i}"
        L += decl_outputs(cn)
        if kind == "rule":
            L.append(inst(cn, prev, (lambda rr: (lambda q: "1'b1" if q == rr else "1'b0"))(name), None))
            L.append(f"  wire {cn}_fire = h_wf_{name};")
        else:
            L.append(inst(cn, prev, lambda q: "1'b0", "EN_" + name))
            L.append(f"  wire {cn}_fire = e_EN_{name};")
        nxt = f"T{i}"
        for x, w in elems:
            if x in state:
                L.append(f"  wire {rng(w)}{nxt}_{x} = ({cn}_fire && {cn}_{x}_en) ? {cn}_{x}_din : {prev}_{x};")
            else:
                L.append(f"  wire {rng(w)}{nxt}_{x} = {cn}_fire ? {cn}_{x.replace('_s_', '_n_')} : {prev}_{x};")
        prev = nxt
    for x, w in elems:
        L.append(f"  wire {rng(w)}F_{x} = {prev}_{x};")
    L.append("  // a dummy register: ABC's bmc3 refuses a purely combinational network")
    L.append("  (* keep *) reg f_tick = 1'b0;")
    L.append("  always @(posedge CLK) f_tick <= 1'b1;")
    L += ["`ifdef FORMAL", "  always @(*) begin"]
    parts = []

    def want(pid):
        parts.append(pid)
        return only is None or only == pid

    L.append("    // environment: a method is called only when ready (bsc's contract with its caller)")
    for _, n, w in inputs:
        if n.startswith("EN_") and "RDY_" + n[3:] in rdys:
            L.append(f"    assume (!e_{n} || h_RDY_{n[3:]});")
    L.append("    // reachable states of FIFO2: (EMPTY_N, FULL_N) = (0, 0) is never entered")
    for n, w in fifos:
        L.append(f"    assume (S_{n}_s_empty || S_{n}_s_full);")
    L.append("    // (A) the predicate of every element fired by the hardware (CAN_FIRE_RL_r, RDY_m: not the arbitration term)")
    L.append("    //     holds in the state the chain presents to it")
    for i, (kind, name) in enumerate(chain):
        if kind == "rule" and want("A:" + name):
            L.append(f"    if (h_wf_{name}) assert (c{i}_cf_{name});")
        elif kind == "method" and "RDY_" + name in rdys and want("A:" + name):
            L.append(f"    if (e_EN_{name}) assert (c{i}_RDY_{name});")
    L.append("    // (B) the final state of the chain is the next state of the hardware")
    fifo_names = [n for n, _ in fifos]
    for x, w in elems:
        n = x.split("_s_")[0]
        if not want("B:" + x):
            continue
        if n in fifo_names and x.endswith("_s_data0"):
            L.append(f"    if (N_{n}_s_empty) assert (F_{x} == N_{x});    // head slot: observable when EMPTY_N")
        elif n in fifo_names and x.endswith("_s_data1"):
            L.append(f"    if (!N_{n}_s_full) assert (F_{x} == N_{x});    // second slot: observable when !FULL_N")
        else:
            L.append(f"    assert (F_{x} == N_{x});")
    L.append("    // (Q) pre-flight: with no rule firing and no method called, nothing changes.  Fails when bsc inlined a firing")
    L.append("    //     condition into the effects instead of routing it through WILL_FIRE_RL_r (the cut would then be incomplete)")
    if want("Q:quiescent"):
        qs = [f"!q0_{x}_en" for x in state]
        for x, w in elems:
            if x not in state:
                qs.append(f"q0_{x.replace('_s_', '_n_')} == S_{x}")
        L.append("    assert (" + " && ".join(qs or ["1'b1"]) + ");")
    if list_parts:
        return None, None, parts, top
    if only is not None and only not in parts:
        raise Unsupported("unknown assertion: " + only)
    L += ["  end", "`endif", "endmodule"]
    os.makedirs(out, exist_ok=True)
    open(os.path.join(out, top + "_ns.v"), "w", encoding="utf-8", newline="\n").write(ns_text)
    open(os.path.join(out, "fifo2_ns.v"), "w", encoding="utf-8", newline="\n").write(FIFO2_NS)
    open(os.path.join(out, "miter.v"), "w", encoding="utf-8", newline="\n").write("\n".join(L) + "\n")
    sby = f"""[options]
mode bmc
depth 1
[engines]
smtbmc yices
[script]
read_verilog -formal -sv -DBSV_NO_INITIAL_BLOCKS fifo2_ns.v {top}_ns.v miter.v
prep -flatten -top sched_miter
opt -full
[files]
fifo2_ns.v
{top}_ns.v
miter.v
"""
    open(os.path.join(out, "check.sby"), "w", encoding="utf-8", newline="\n").write(sby)
    summary = (f"{top}: {len(state)} registers, {len(fifos)} FIFO2, {len(rules)} rules, chain of {len(chain)} copies ("
               + ", ".join(n for _, n in chain) + f"), {len(parts)} assertions"
               + (f"; MUTANT: rule {mutate} fed WILL_FIRE=1" if mutate else ""))
    return summary, sby, parts, top


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    opts = {"run": False, "tools": None, "only": None, "list": False, "mutate": None}
    pos = []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--run":
            opts["run"] = True
        elif a == "--list-parts":
            opts["list"] = True
        elif a in ("--tools", "--mutate-fire", "--only"):
            i += 1
            opts[{"--tools": "tools", "--mutate-fire": "mutate", "--only": "only"}[a]] = args[i]
        elif a.startswith("--only="):
            opts["only"] = a[7:]
        elif a in ("-h", "--help"):
            print(__doc__)
            return 0
        elif a == "--version":
            print("bsc-sched-check " + __version__)
            return 0
        elif a.startswith("--"):
            print("unknown option " + a, file=sys.stderr)
            return 2
        else:
            pos.append(a)
        i += 1
    if len(pos) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        summary, _, parts, top = generate(pos[0], pos[1], pos[2], opts["only"], opts["list"], opts["mutate"])
    except Unsupported as e:
        print("bsc-sched-check: unsupported input: " + str(e), file=sys.stderr)
        return 2
    except OSError as e:
        print("bsc-sched-check: " + str(e), file=sys.stderr)
        return 2
    if opts["list"]:
        print("\n".join(parts))
        return 0
    print(summary)
    if not opts["run"]:
        return 0
    env = dict(os.environ)
    if opts["tools"]:
        env["PATH"] = os.path.join(opts["tools"], "bin") + os.pathsep + opts["tools"] + os.pathsep + env["PATH"]
    if opts["only"] is None:
        qdir = os.path.join(pos[2], "preflight")
        generate(pos[0], pos[1], qdir, "Q:quiescent", False, opts["mutate"])
        try:
            with open(os.path.join(qdir, "sby.log"), "w") as f:
                qrc = subprocess.call(["sby", "-f", "check.sby"], cwd=qdir, env=env, stdout=f, stderr=subprocess.STDOUT)
        except FileNotFoundError:
            print("bsc-sched-check: sby not found (use --tools DIR)", file=sys.stderr)
            return 2
        if qrc != 0:
            print("bsc-sched-check: unsupported input: some rule effects are not gated by WILL_FIRE_RL_* "
                  "(bsc inlined a firing condition); the cut would be incomplete, see " + qdir, file=sys.stderr)
            return 2
    log = os.path.join(pos[2], "sby.log")
    with open(log, "w") as f:
        rc = subprocess.call(["sby", "-f", "check.sby"], cwd=pos[2], env=env, stdout=f, stderr=subprocess.STDOUT)
    if rc == 0:
        print("PASS: %d assertions hold" % len(parts))
        return 0
    txt = open(log, errors="replace").read()
    if "Assert failed" in txt or "DONE (FAIL" in txt or "Status: failed" in txt:
        fails = sorted(set(re.findall(r"Assert failed in sched_miter: (\S+)", txt)))
        print("FAIL: scheduler mismatch; " + (f"{len(fails)} failing assertion(s)" if fails else "see " + log))
        return 1
    print("bsc-sched-check: solver error, see " + log, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
