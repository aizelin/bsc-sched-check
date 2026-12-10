// Copyright 2026 The bsc-sched-check Authors
// SPDX-License-Identifier: Apache-2.0
// Two rules that conflict on their registers, plus a method that writes one of them.
package Conflict;

interface ConflictIfc;
  method Action set(Bit#(8) v);
  method Bit#(8) get();
endinterface

(* synthesize *)
module mkConflict(ConflictIfc);
  Reg#(Bit#(8)) a <- mkReg(0);
  Reg#(Bit#(8)) b <- mkReg(1);

  // r1 reads b and writes a; r2 reads a and writes b: neither can precede the other.
  (* descending_urgency = "r2, r1" *)
  rule r1 (a < 200);
    a <= b + 1;
  endrule

  rule r2 (b != 7);
    b <= a;
  endrule

  method Action set(Bit#(8) v);
    a <= v;
  endmethod

  method Bit#(8) get() = a;
endmodule
endpackage
