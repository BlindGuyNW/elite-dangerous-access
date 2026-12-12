; Same-image synthetic target only. These are invented registers, not game code.
option casemap:none
PUBLIC LifetimeFixtureBoundary
PUBLIC LifetimeFixtureSite
.code
LifetimeFixtureBoundary PROC FRAME
    push rdi
    .pushreg rdi
    push rsi
    .pushreg rsi
    push rbx
    .pushreg rbx
    push r15
    .pushreg r15
    sub rsp, 28h
    .allocstack 28h
    .endprolog
    mov rdi, [rcx]
    mov rax, [rcx+8]
    mov rdx, rax
    mov rsi, [rcx+10h]
    lea r15, [rsi+28h]
    mov rbx, r15
    mov rcx, rdi
LifetimeFixtureSite LABEL BYTE
    nop
    add rsp, 28h
    pop r15
    pop rbx
    pop rsi
    pop rdi
    ret
LifetimeFixtureBoundary ENDP
END
