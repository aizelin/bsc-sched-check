// Copyright 2026 The bsc-sched-check Authors
// SPDX-License-Identifier: Apache-2.0
// Two-stage pipeline whose rules carry implicit guards (FIFO first/enq/deq) and an explicit one.
package Guard;
import FIFO::*;

interface GuardIfc;
  method Action push(Bit#(8) v);
  method ActionValue#(Bit#(8)) pop();
endinterface

(* synthesize *)
module mkGuard(GuardIfc);
  FIFO#(Bit#(8)) s1 <- mkFIFO;
  FIFO#(Bit#(8)) s2 <- mkFIFO;
  Reg#(Bit#(8)) seen <- mkReg(0);
  Reg#(Bool) busy <- mkReg(False);

  rule stage (!busy);
    s2.enq(s1.first + 1);
    s1.deq;
    seen <= seen + 1;
  endrule

  rule toggle (seen[0] == 1);
    busy <= !busy;
  endrule

  method Action push(Bit#(8) v);
    s1.enq(v);
  endmethod

  method ActionValue#(Bit#(8)) pop();
    s2.deq;
    return s2.first;
  endmethod
endmodule
endpackage
