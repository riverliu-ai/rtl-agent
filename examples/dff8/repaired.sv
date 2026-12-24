module top_module(
    input clk,
    input [7:0] d,
    output reg [7:0] q
);
    always @(posedge clk) begin
        q <= d; // Non-blocking assignment for sequential logic
    end

    initial begin
        q = 8'b0; // Initialize output register
    end
endmodule
