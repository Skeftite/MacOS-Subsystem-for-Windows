/* Variadic Mac functions: save the System V argument registers in memory,
   then call the C implementation with a pointer to them.
   Layout (struct args in libsystem.c): 6 integer, 8 floating, stack pointer. */

.intel_syntax noprefix
.text

.macro VARIADIC name, impl
.globl \name
\name:
    push rbp
    mov rbp, rsp
    sub rsp, 128
    mov [rsp + 0], rdi
    mov [rsp + 8], rsi
    mov [rsp + 16], rdx
    mov [rsp + 24], rcx
    mov [rsp + 32], r8
    mov [rsp + 40], r9
    movq qword ptr [rsp + 48], xmm0
    movq qword ptr [rsp + 56], xmm1
    movq qword ptr [rsp + 64], xmm2
    movq qword ptr [rsp + 72], xmm3
    movq qword ptr [rsp + 80], xmm4
    movq qword ptr [rsp + 88], xmm5
    movq qword ptr [rsp + 96], xmm6
    movq qword ptr [rsp + 104], xmm7
    lea rax, [rbp + 16]
    mov [rsp + 112], rax
    mov rdi, rsp
    call \impl
    leave
    ret
.endm

VARIADIC thunk_printf, impl_printf
VARIADIC thunk_fprintf, impl_fprintf
VARIADIC thunk_sprintf, impl_sprintf
VARIADIC thunk_snprintf, impl_snprintf
VARIADIC thunk_sprintf_chk, impl_sprintf_chk
VARIADIC thunk_snprintf_chk, impl_snprintf_chk

/* Large stack frames: touch each page in turn so Windows grows the stack.
   rax is the frame size; every register must be preserved. */
.globl thunk_chkstk
thunk_chkstk:
    push rcx
    push rax
    lea rcx, [rsp + 24]
1:  cmp rax, 4096
    jb 2f
    sub rcx, 4096
    test [rcx], rcx
    sub rax, 4096
    jmp 1b
2:  sub rcx, rax
    test [rcx], rcx
    pop rax
    pop rcx
    ret
