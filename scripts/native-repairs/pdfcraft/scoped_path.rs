//! Original repair candidate for workspace-anchored path resolution.
//! Not wired into the installed PdfCraft binary. Does not change OS permissions.
//! Like path-based guards generally, this does not prevent concurrent filesystem
//! replacement between validation and a later open. Callers must open the returned
//! resolved path, not the original input. Absolute local paths only on Windows.
use std::io;
use std::path::{Component, Path, PathBuf};

fn refused(message: &str) -> io::Error {
    io::Error::new(io::ErrorKind::PermissionDenied, message)
}

fn same_component(a: Component<'_>, b: Component<'_>) -> bool {
    if a == b { return true; }
    match (a, b) {
        (Component::Prefix(a), Component::Prefix(b)) => {
            use std::path::Prefix::{Disk, VerbatimDisk};
            match (a.kind(), b.kind()) {
                (Disk(a) | VerbatimDisk(a), Disk(b) | VerbatimDisk(b)) => a.eq_ignore_ascii_case(&b),
                _ => false,
            }
        }
        _ => false,
    }
}

fn inside(path: &Path, root: &Path) -> bool {
    let mut parts = path.components();
    root.components().all(|part| parts.next().is_some_and(|next| same_component(part, next)))
}

fn normal_name(name: &std::ffi::OsStr) -> bool {
    if !cfg!(windows) { return true; }
    let text = name.to_string_lossy();
    if text.chars().any(|c| c.is_control() || matches!(c, ':' | '<' | '>' | '"' | '|' | '?' | '*'))
        || text.ends_with(['.', ' ']) { return false; }
    let stem = text.split('.').next().unwrap_or("").trim_end_matches(' ').to_ascii_uppercase();
    let serial_device = ["COM", "LPT"].iter().any(|prefix| stem.strip_prefix(prefix)
        .is_some_and(|tail| matches!(tail, "0" | "1" | "2" | "3" | "4" | "5" | "6" | "7" | "8" | "9" | "\u{b9}" | "\u{b2}" | "\u{b3}")));
    !matches!(stem.as_str(), "CON" | "PRN" | "AUX" | "NUL" | "CLOCK$" | "CONIN$" | "CONOUT$")
        && !serial_device
}

/// Resolve within a previously selected canonical root without visiting its
/// parents. Aliases outside that root and parent traversal are refused even if
/// they could eventually lead back inside. Missing tails are allowed for writes
/// only. Existing links are followed and checked; dangling links are refused.
pub fn resolve_scoped(root: &Path, target: &Path, for_write: bool) -> io::Result<PathBuf> {
    resolve_using(root, target, for_write, |p| std::fs::canonicalize(p))
}

fn resolve_using<F>(root: &Path, target: &Path, for_write: bool, mut canonicalize: F) -> io::Result<PathBuf>
where F: FnMut(&Path) -> io::Result<PathBuf> {
    if !root.is_absolute() || !target.is_absolute() {
        return Err(refused("absolute root and target required"));
    }
    if cfg!(windows) && !matches!(root.components().next(),
        Some(Component::Prefix(p)) if matches!(p.kind(), std::path::Prefix::Disk(_) | std::path::Prefix::VerbatimDisk(_))) {
        return Err(refused("repair candidate supports local Windows disks only"));
    }
    let components: Vec<_> = target.components().collect();
    if components.iter().any(|part| matches!(part, Component::ParentDir)) {
        return Err(refused("parent traversal is not supported"));
    }
    if components.iter().any(|part| matches!(part, Component::Normal(name) if !normal_name(name))) {
        return Err(refused("unsupported path component"));
    }
    // Fail before resolving a target outside the selected root.
    if !inside(target, root) { return Err(refused("target is outside selected root")); }
    let resolved_root = canonicalize(root)?;
    if !inside(&resolved_root, root) || !inside(root, &resolved_root) {
        return Err(refused("selected root changed or is not canonical"));
    }
    if !resolved_root.is_dir() { return Err(refused("selected root is not a directory")); }
    let mut resolved = resolved_root.clone();
    let mut missing = false;
    for part in components.into_iter().skip(root.components().count()) {
        let name = match part {
            Component::Normal(name) if normal_name(name) => name,
            Component::CurDir => continue,
            _ => return Err(refused("unsupported path component")),
        };
        let next = resolved.join(name);
        if missing { resolved = next; continue; }
        // Windows can report PATH_NOT_FOUND beneath a regular file. Only a
        // verified directory can anchor a missing output tail.
        if !std::fs::metadata(&resolved)?.is_dir() {
            return Err(refused("existing path parent is not a directory"));
        }
        // Check the directory entry before accepting a missing output. A broken
        // link has an entry, so canonicalization must fail rather than treating
        // it as a fresh destination.
        match std::fs::symlink_metadata(&next) {
            Ok(_) => {
                resolved = canonicalize(&next)?;
                if !inside(&resolved, &resolved_root) {
                    return Err(refused("link leaves selected root"));
                }
            }
            Err(error) if for_write && error.kind() == io::ErrorKind::NotFound => {
                missing = true;
                resolved = next;
            }
            Err(error) => return Err(error),
        }
    }
    Ok(resolved)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::atomic::{AtomicUsize, Ordering};
    static NEXT: AtomicUsize = AtomicUsize::new(0);
    struct Fixture(PathBuf);
    impl Fixture {
        fn new() -> Self {
            let path = std::env::temp_dir().join(format!("cofai-pdf-root-{}-{}", std::process::id(), NEXT.fetch_add(1, Ordering::Relaxed)));
            std::fs::create_dir(&path).unwrap();
            Self(path.canonicalize().unwrap())
        }
    }
    impl Drop for Fixture { fn drop(&mut self) { let _ = std::fs::remove_dir_all(&self.0); } }

    #[test]
    fn reads_and_new_outputs_never_resolve_ancestors() {
        let f = Fixture::new();
        std::fs::write(f.0.join("source.png"), b"test").unwrap();
        for (tail, write) in [("source.png", false), ("new/sub/out.pdf", true)] {
            let result = resolve_using(&f.0, &f.0.join(tail), write, |path| {
                assert!(inside(path, &f.0), "attempted ancestor lookup");
                std::fs::canonicalize(path)
            }).unwrap();
            assert!(inside(&result, &f.0));
        }
        assert!(!f.0.join("new").exists(), "resolution must not create files");
    }

    #[test]
    fn outside_and_traversal_rejected_without_target_lookups() {
        let f = Fixture::new();
        let sibling = f.0.with_file_name(format!("{}-sibling", f.0.file_name().unwrap().to_string_lossy()));
        // PathBuf::join normalizes '..' on a Windows verbatim base. Construct
        // the raw path directly so the guard actually receives traversal.
        let sep = std::path::MAIN_SEPARATOR;
        let missing_traversal = PathBuf::from(format!("{}{sep}missing{sep}..{sep}outside.pdf", f.0.display()));
        assert!(missing_traversal.components().any(|part| matches!(part, Component::ParentDir)));
        for target in [sibling.join("x.pdf"), f.0.join("../x.pdf"),
            missing_traversal, PathBuf::from("relative.pdf")] {
            assert!(resolve_using(&f.0, &target, true, |_| panic!("unexpected resolution")).is_err());
        }
    }

    #[test]
    fn missing_read_and_non_directory_parent_rejected() {
        let f = Fixture::new();
        assert!(resolve_scoped(&f.0, &f.0.join("missing.pdf"), false).is_err());
        std::fs::write(f.0.join("file"), b"x").unwrap();
        assert!(resolve_scoped(&f.0, &f.0.join("file/child.pdf"), true).is_err());
    }

    #[test]
    fn canonicalization_denial_is_not_treated_as_missing_output() {
        let f = Fixture::new();
        let file = f.0.join("existing.pdf");
        std::fs::write(&file, b"keep").unwrap();
        assert!(resolve_using(&f.0, &file, true, |path| {
            if path == file { Err(refused("simulated denied lookup")) } else { std::fs::canonicalize(path) }
        }).is_err());
        assert_eq!(std::fs::read(file).unwrap(), b"keep");
    }

    #[test]
    fn replaced_root_and_resolved_escape_are_rejected() {
        let f = Fixture::new();
        let outside = Fixture::new();
        let file = f.0.join("existing.pdf");
        std::fs::write(&file, b"keep").unwrap();
        assert!(resolve_using(&f.0, &f.0.join("new.pdf"), true,
            |_| Ok(outside.0.clone())).is_err());
        assert!(resolve_using(&f.0, &file, false, |path| {
            if path == file { Ok(outside.0.join("secret.pdf")) } else { std::fs::canonicalize(path) }
        }).is_err());
    }

    #[cfg(windows)]
    #[test]
    fn disk_spellings_work_but_device_names_are_rejected() {
        let f = Fixture::new();
        let ordinary = PathBuf::from(f.0.to_string_lossy().strip_prefix(r"\\?\").unwrap().to_owned());
        assert!(resolve_scoped(&f.0, &ordinary.join("new.pdf"), true).is_ok());
        for tail in ["NUL", "NUL .pdf", "aux.pdf", "COM1.txt", "COM\u{b9}.txt", "file:stream", "trailing.", "trailing "] {
            assert!(resolve_scoped(&f.0, &f.0.join(tail), true).is_err(), "{tail}");
        }
        for target in [r"\\.\NUL", r"\\?\GLOBALROOT\Device\Null", r"\\invalid-host\share\x.pdf"] {
            assert!(resolve_using(&f.0, Path::new(target), true, |_| panic!("foreign path resolved")).is_err());
        }
    }

    #[cfg(windows)]
    #[test]
    fn real_junction_escape_and_dangling_junction_rejected() {
        let f = Fixture::new();
        let outside = Fixture::new();
        let link = f.0.join("escape");
        let plain = |p: &Path| p.to_string_lossy().strip_prefix(r"\\?\").unwrap().to_owned();
        let result = std::process::Command::new("cmd.exe")
            .args(["/d", "/c", "mklink", "/J", &plain(&link), &plain(&outside.0)])
            .output().unwrap();
        assert!(result.status.success(), "junction fixture creation failed: {}", String::from_utf8_lossy(&result.stderr));
        // Remove only the junction, never recurse through its external target.
        struct Link(PathBuf);
        impl Drop for Link { fn drop(&mut self) { let _ = std::fs::remove_dir(&self.0); } }
        let _link = Link(link.clone());
        std::fs::write(outside.0.join("keep.pdf"), b"untouched").unwrap();
        assert!(resolve_scoped(&f.0, &link.join("new.pdf"), true).is_err());
        assert!(resolve_scoped(&f.0, &link.join("keep.pdf"), false).is_err());
        assert_eq!(std::fs::read(outside.0.join("keep.pdf")).unwrap(), b"untouched");
        // Turn this test-owned junction into a dangling link with no content
        // destruction: move the verified target to a sibling test-owned name.
        let moved = outside.0.with_extension("moved");
        assert_eq!(moved.parent(), outside.0.parent());
        std::fs::rename(&outside.0, &moved).unwrap();
        let _moved = Fixture(moved);
        assert!(resolve_scoped(&f.0, &link.join("new.pdf"), true).is_err());
    }
}
