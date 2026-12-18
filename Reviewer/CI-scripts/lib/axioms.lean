import Lean
/-!

# The axioms of the changed library files, from the build, checked again by the kernel

Run by `../80-question-evidence`, after the build, with the project's Lean environment.

It reads the whole library as the build compiled it, and lists the axioms every declaration in
the files the change adds or modifies depends on. Anything but Lean's three standard axioms
(`propext`, `Classical.choice`, `Quot.sound`) is reported: that catches `sorryAx`, a declared
`axiom`, and `Lean.ofReduceBool` from `native_decide`.

The build ran the change's own code, which could have written to the build's output. So the
library's compiled files aren't trusted as they are: every declaration of `PhyslibFrontier` is
first checked again by Lean's kernel (`Kernel.Environment.replay`, as lean4checker does), on top of the
packages (Mathlib, Physlib and the rest), which CI mounts read-only from the downloaded
dependencies, where no build can write. A compiled file that doesn't match a valid proof fails the
check rather than fooling it, and the axioms are then read from declarations the kernel accepted.

Prints one `AXIOM <file> <declaration> depends on <axiom>` line for each problem, or `KERNEL <message>` if
the kernel rejects the library, and exits with 1. Prints `AXIOMS-OK <declarations the kernel checked>
<declarations in changed files>` and exits with 0 if there are none.
-/
open Lean Core

/-- The files the change adds or modifies. -/
def changedFiles : IO (Std.HashSet String) := do
  let path := (← IO.getEnv "CI_CHANGED_FILES").getD "/ci-input/changed-files.txt"
  let lines ← IO.FS.lines path
  return Std.HashSet.ofArray (lines.filter (!·.trimAscii.isEmpty))

/-- The file path (as a string e.g. `PhyslibFrontier/Foo/Bar.lean`) of the module `mod`. -/
def moduleToFilePathString (mod : Name) : String :=
  ((System.mkFilePath (mod.toString.splitToList (· == '.'))).addExtension "lean").toString

def root : Name := `PhyslibFrontier

def allowed : List Name := [``propext, ``Classical.choice, ``Quot.sound]

/-- The axioms the declarations in `toCheck` depend on, in the kernel-checked library: the problems. -/
def problems (checked : Environment) (toCheck : Array (Name × String)) : IO (Array String) := do
  let ctx : Core.Context := { fileName := "", fileMap := default }
  let state : Core.State := { env := checked }
  Prod.fst <$> (CoreM.toIO · ctx state) do
    let mut found : Array String := #[]
    for (decl, file) in toCheck do
      for used in (← collectAxioms decl) do
        unless allowed.contains used do
          found := found.push s!"AXIOM {file} {decl} depends on {used}"
    return found

/-- A compiled module's data with all its declarations: for a file using the module system, its
`.olean.private` part, read on top of the `.olean` and `.olean.server` parts, as Lean itself reads them. -/
def readAll (name : Name) : IO ModuleData := do
  let file ← findOLean name
  let priv := OLeanLevel.private.adjustFileName file
  let parts ← if ← priv.pathExists then
      readModuleDataParts #[file, OLeanLevel.server.adjustFileName file, priv]
    else readModuleDataParts #[file]
  match parts.back? with
  | some (data, _) => return data
  | none => throw <| IO.userError s!"no compiled data for {name}"

unsafe def main (_ : List String) : IO UInt32 := do
  initSearchPath (← findSysroot)
  let changed ← changedFiles
  -- The library as the build compiled it, read straight from its compiled files (not imported, so the
  -- packages are loaded only once, below): which modules are the project's, what they import from the
  -- packages, and the declarations each holds.
  let mut seen : NameSet := {}
  let mut queue : Array Name := #[root]
  let mut external : Array Import := #[]
  let mut constants : Std.HashMap Name ConstantInfo := {}
  let mut toCheck : Array (Name × String) := #[]
  while !queue.isEmpty do
    let name := queue.back!
    queue := queue.pop
    if seen.contains name then continue
    seen := seen.insert name
    let data ← readAll name
    for imp in data.imports do
      if imp.module.getRoot == root then
        queue := queue.push imp.module
      else if !external.any (·.module == imp.module) then
        external := external.push imp
    let file := moduleToFilePathString name
    for c in data.constants do
      constants := constants.insert c.name c
      if changed.contains file then toCheck := toCheck.push (c.name, file)
  -- The packages alone, then every declaration of the library added again through the kernel.
  let base ← importModules external {} (loadExts := false)
  match (← (base.toKernelEnv.replay constants).toBaseIO) with
  | .error e =>
    IO.println s!"KERNEL {e}"
    return 1
  | .ok kernel =>
    let found ← problems (Environment.ofKernelEnv kernel) toCheck
    for line in found do IO.println line
    if found.isEmpty then
      IO.println s!"AXIOMS-OK {constants.size} {toCheck.size}"
      return 0
    return 1
