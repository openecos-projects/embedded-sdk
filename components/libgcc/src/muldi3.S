#define FUNC_TYPE(X)	.type X,@function
#define FUNC_SIZE(X)	.size X,.-X

#define FUNC_BEGIN(X)		\
	.globl X;		\
	FUNC_TYPE (X);		\
X:

#define FUNC_END(X)		\
	FUNC_SIZE(X)


FUNC_BEGIN (__muldi3)
#if __riscv_xlen == 32
  /* ilp32[e]: a1:a0 times a3:a2, keeping the low 64 bits. */
  mv     a4, a0
  mv     a5, a1
  li     a0, 0
  li     a1, 0
.Lmul64:
  andi   t0, a2, 1
  beqz   t0, .Lshift
  add    a0, a0, a4
  sltu   t0, a0, a4
  add    a1, a1, a5
  add    a1, a1, t0
.Lshift:
  srli   t0, a4, 31
  slli   a5, a5, 1
  or     a5, a5, t0
  slli   a4, a4, 1
  slli   t0, a3, 31
  srli   a2, a2, 1
  or     a2, a2, t0
  srli   a3, a3, 1
  or     t0, a2, a3
  bnez   t0, .Lmul64
#else
  mv     a2, a0
  li     a0, 0
.L1:
  andi   a3, a1, 1
  beqz   a3, .L2
  add    a0, a0, a2
.L2:
  srli   a1, a1, 1
  slli   a2, a2, 1
  bnez   a1, .L1
#endif
  ret
FUNC_END (__muldi3)