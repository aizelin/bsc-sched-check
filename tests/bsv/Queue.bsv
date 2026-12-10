// Copyright 2026 The bsc-sched-check Authors
// SPDX-License-Identifier: Apache-2.0
// A producer and a consumer around a two-element FIFO, with an accumulator.
package Queue;
import FIFO::*;

interface QueueIfc;
  method Action put(Bit#(8) v);
  method Bit#(16) total();
endinterface

(* synthesize *)
module mkQueue(QueueIfc);
  FIFO#(Bit#(8)) q <- mkFIFO;
  Reg#(Bit#(16)) acc <- mkReg(0);
  Reg#(Bit#(4)) cnt <- mkReg(0);

  rule consume (cnt != 14);
    q.deq;
    acc <= acc + zeroExtend(q.first);
    cnt <= cnt + 1;
  endrule

  rule reset_cnt (cnt == 14);
    cnt <= 0;
  endrule

  method Action put(Bit#(8) v);
    q.enq(v);
  endmethod

  method Bit#(16) total() = acc;
endmodule

// Same design with a bare FIFO guard: bsc inlines the rule's firing condition into the effects, which the tool
// cannot cut (it must refuse this module).
(* synthesize *)
module mkQueueInl(QueueIfc);
  FIFO#(Bit#(8)) q <- mkFIFO;
  Reg#(Bit#(16)) acc <- mkReg(0);

  rule consume;
    q.deq;
    acc <= acc + zeroExtend(q.first);
  endrule

  method Action put(Bit#(8) v);
    q.enq(v);
  endmethod

  method Bit#(16) total() = acc;
endmodule
endpackage
