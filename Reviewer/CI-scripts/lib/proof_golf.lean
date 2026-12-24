import Lean
/-!

# Comparing two versions of one proof

Run by `70-proof-golf`, from the built project:
`lake env lean --run proof_golf.lean <mode> <module> <original> <replacement>`,
where the last two are the same file before and after the change.

The two files must be the same, byte for byte, outside the proof of one `lemma` or `theorem`. Lean's own parser
says where that proof starts and ends, so nothing in it can add another declaration unnoticed.

Everything before that lemma is elaborated once. Then, by `<mode>`:

- `compare` elaborates both versions from that same state, checks they declare the same things with the same types,
  and prints `{"declaration", "line", "original", "replacement"}`, the last two being the proofs' token counts.
- `original` or `replacement` elaborates only that version, and prints `{"heartbeats"}`. One version to a process, so
  neither finds caches the other filled.

A token is an atom or identifier of Lean's syntax tree, so whitespace, line breaks and comments don't count.
Heartbeats are Lean's own measure of work (small memory allocations), here a thousand times finer than
`maxHeartbeats`, for the whole lemma including the kernel's check of it, with linters off and nothing asynchronous.

A problem with the change is printed as `{"problem"}`, with exit code 1.
-/

open Lean Elab

def fail {α} (message : String) : IO α := throw <| IO.userError message

/-- One version of the lemma: its command, and the part of it that is the proof (from `:=` on). -/
structure Version where
  cmd : Syntax
  proof : Syntax
  ctx : Parser.InputContext

/-- The bytes of `s` from `start` on. -/
def bytesFrom (s : String) (start : String.Pos.Raw) : ByteArray :=
  s.toUTF8.extract start.byteIdx s.utf8ByteSize

/-- The first byte at which the two files differ. -/
def firstDifference (a b : ByteArray) : Nat := Id.run do
  let n := min a.size b.size
  for i in [0:n] do
    if a[i]! != b[i]! then return i
  return n

/-- The number of atoms and identifiers. -/
partial def tokens : Syntax → Nat
  | .node _ _ args => args.foldl (fun n s => n + tokens s) 0
  | .atom .. | .ident .. => 1
  | .missing => 0

/-- The proof in a command holding one `lemma` (Mathlib's syntax) or `theorem`. -/
def proof? (cmd : Syntax) : Option Syntax := do
  let decl ← cmd.find? fun s => s.isOfKind `lemma || s.isOfKind ``Parser.Command.theorem
  guard <| !(cmd.find? (·.isOfKind ``Parser.Command.mutual)).isSome
  decl.find? fun s => s.isOfKind ``Parser.Command.declValSimple || s.isOfKind ``Parser.Command.declValEqns
    || s.isOfKind ``Parser.Command.whereStructInst

def start (s : Syntax) : String.Pos.Raw := s.getPos?.getD 0
def stop (s : Syntax) : String.Pos.Raw := s.getTailPos?.getD 0

def errorsIn (messages : MessageLog) : IO (List String) := do
  (messages.toList.filter (·.severity == .error)).mapM (·.toString)

/-- Parse the next command. -/
def parse (ctx : Parser.InputContext) (state : Command.State) (from_ : Parser.ModuleParserState) :
    Syntax × Parser.ModuleParserState × MessageLog :=
  let scope := state.scopes.head!
  Parser.parseCommand ctx
    { env := state.env, options := scope.opts, currNamespace := scope.currNamespace, openDecls := scope.openDecls }
    from_ {}

/-- Elaborate a command, without linters. -/
def elaborate (ctx : Parser.InputContext) (state : Command.State) (cmd : Syntax) : IO Command.State := do
  let context : Command.Context :=
    { fileName := ctx.fileName, fileMap := ctx.fileMap, cmdPos := start cmd, snap? := none, cancelTk? := none }
  let run := (withRef cmd (Command.elabCommand cmd)).run context |>.run { state with messages := {} }
  match ← run.toBaseIO with
  | .ok (_, state) => return state
  | .error e => fail s!"couldn't elaborate: {← e.toMessageData.toString}"

/-- Elaborate one version, which must succeed and say nothing (a `sorry` is a warning). -/
def Version.elaborate (v : Version) (state : Command.State) : IO Command.State := do
  let state ← _root_.elaborate v.ctx state v.cmd
  if let some message := state.messages.toList.find? (!·.isSilent) then
    fail s!"the lemma doesn't compile cleanly: {← message.toString}"
  return state

/-- The name as written, without the prefix a private one gets (which makes it look internal). -/
def written (name : Name) : Name := (privateToUserName? name).getD name

/-- What a version declares, leaving out what Lean generates under internal names. -/
def declared (before after : Command.State) : Array ConstantInfo :=
  after.env.constants.map₂.foldl (init := #[]) fun found name info =>
    if (written name).isInternalDetail || before.env.constants.map₂.contains name then found else found.push info

/-- Check that both versions declare the same things, with the same types; returns the lemma's name. -/
def sameStatement (original replacement : Array ConstantInfo) : IO Name := do
  let sort (infos : Array ConstantInfo) := infos.qsort fun a b => a.name.lt b.name
  let (original, replacement) := (sort original, sort replacement)
  unless original.map (·.name) == replacement.map (·.name) do
    fail s!"the replacement declares {replacement.map (written ·.name)}, not {original.map (written ·.name)}"
  for a in original, b in replacement do
    unless a.isTheorem == b.isTheorem && a.levelParams == b.levelParams && a.type == b.type do
      fail s!"the statement of `{written a.name}` changed"
  let some lemma_ := original.find? (·.isTheorem) | fail "the changed declaration isn't a lemma"
  return written lemma_.name

def run (mode : String) (module : Name) (originalPath replacementPath : System.FilePath) : IO Json := do
  let original ← IO.FS.readFile originalPath
  let replacement ← IO.FS.readFile replacementPath
  -- Lean's positions are in the text with these converted, so they wouldn't match the file's own bytes.
  if original.contains '\r' || replacement.contains '\r' then fail "the file has Windows line endings"
  let difference := firstDifference original.toUTF8 replacement.toUTF8
  let ctx := Parser.mkInputContext original originalPath.toString
  let (header, position, messages) ← Parser.parseHeader ctx
  let opts := Elab.async.set {} false
  let (env, messages) ← processHeader header opts messages ctx (mainModule := module)
  unless (← errorsIn messages).isEmpty do fail s!"the imports don't load: {← errorsIn messages}"
  let mut state := Command.mkState env {} opts
  let mut position := position
  repeat
    let (cmd, next, messages) := parse ctx state position
    if Parser.isTerminalCommand cmd then
      fail "the change is outside a proof, after the last declaration"
    unless (← errorsIn messages).isEmpty do fail s!"the original doesn't parse: {← errorsIn messages}"
    if (stop cmd).byteIdx ≤ difference then
      state ← elaborate ctx state cmd
      unless (← errorsIn state.messages).isEmpty do
        fail s!"the original doesn't compile: {← errorsIn state.messages}"
      position := next
      continue
    -- The first command the change touches.
    let outside := s!"the change is outside the proof of a lemma (line {(ctx.fileMap.toPosition ⟨difference⟩).line})"
    let some proof := proof? cmd | fail outside
    unless (start proof).byteIdx ≤ difference && difference < (stop proof).byteIdx do fail outside
    let ctx' := Parser.mkInputContext replacement replacementPath.toString
    let (cmd', _, messages) := parse ctx' state position
    unless (← errorsIn messages).isEmpty do fail s!"the replacement doesn't parse: {← errorsIn messages}"
    let some proof' := proof? cmd' | fail "the replacement isn't one lemma with a proof"
    unless start proof == start proof' do fail "the statement changed"
    unless bytesFrom original (stop cmd) == bytesFrom replacement (stop cmd') do
      fail "the change isn't only to one proof: something after it differs too"
    let version : Version := { cmd, proof, ctx }
    let version' : Version := { cmd := cmd', proof := proof', ctx := ctx' }
    match mode with
    | "compare" =>
      let after ← version.elaborate state
      let after' ← version'.elaborate state
      let name ← sameStatement (declared state after) (declared state after')
      return .mkObj [("declaration", name.toString), ("line", (ctx.fileMap.toPosition (start cmd)).line),
        ("original", tokens proof), ("replacement", tokens proof')]
    | _ =>
      let measured := if mode == "original" then version else version'
      let before ← IO.getNumHeartbeats
      let _ ← measured.elaborate state
      return .mkObj [("heartbeats", (← IO.getNumHeartbeats) - before)]
  fail "unreachable"

unsafe def main (args : List String) : IO UInt32 := do
  let [mode, module, original, replacement] := args
    | IO.eprintln "usage: proof_golf.lean compare|original|replacement <module> <original> <replacement>"; return 2
  initSearchPath (← findSysroot)
  enableInitializersExecution
  try
    IO.println (← run mode module.toName original replacement).compress
    return 0
  catch e =>
    IO.println (Json.mkObj [("problem", toString e)]).compress
    return 1
