; Owned test image only. This preserves Windows x64 nonvolatile registers and
; gives the debugger the same proven RDI/RBX relation as the game candidate.
option casemap:none
EXTERN FixtureMovieAdvance:PROC
PUBLIC FixtureAdvanceBoundary
PUBLIC FixtureReturnSite
PUBLIC FixtureForeignBreak
PUBLIC FixtureForeignBreakpointSite
.code
FixtureAdvanceBoundary PROC FRAME
    push rdi
    .pushreg rdi
    push rbx
    .pushreg rbx
    sub rsp, 28h
    .allocstack 28h
    .endprolog
    mov rdi, rcx
    lea rbx, [rdi+70h]
    call FixtureMovieAdvance
FixtureReturnSite LABEL BYTE
    mov byte ptr [rdi+4eh], 1
    add rsp, 28h
    pop rbx
    pop rdi
    ret
FixtureAdvanceBoundary ENDP
; This precompiled fixture instruction tests forwarding of somebody else's
; breakpoint. The helper never writes an INT3 into any target image.
FixtureForeignBreak PROC
FixtureForeignBreakpointSite LABEL BYTE
    int 3
    ret
FixtureForeignBreak ENDP
END
