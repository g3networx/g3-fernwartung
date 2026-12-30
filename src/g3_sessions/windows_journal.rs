use super::Record;
use sha2::{Digest, Sha256};
use std::{
    fs::{File, OpenOptions},
    io::{self, Read, Seek, SeekFrom, Write},
    os::windows::fs::OpenOptionsExt,
    path::{Path, PathBuf},
};

const SLOT_BYTES: usize = 4096;
const HEADER_BYTES: usize = 34; // JSON length (u16 LE) followed by its SHA-256.

pub(super) struct Journal {
    file: File,
    next_slot: usize,
    pub(super) path: PathBuf,
}

impl Journal {
    pub(super) fn create(folder: &Path, record: &Record) -> io::Result<Self> {
        std::fs::create_dir_all(folder)?;
        let path = folder.join(format!("{}.g3j", record.event));
        let file = Self::writer().create_new(true).open(&path)?;
        let mut journal = Self { file, next_slot: 0, path };
        journal.write(record)?;
        Ok(journal)
    }

    fn writer() -> OpenOptions {
        let mut options = OpenOptions::new();
        options.write(true).share_mode(1 | 4); // Read and delete sharing, single writer.
        options
    }

    pub(super) fn finish_recovery(path: &Path, record: &Record) -> io::Result<()> {
        let (slot, _) = Self::latest(path).ok_or_else(|| {
            io::Error::new(io::ErrorKind::InvalidData, "No valid session journal checkpoint")
        })?;
        let file = Self::writer().open(path)?;
        Self { file, next_slot: 1 - slot, path: path.to_owned() }.write(record)
    }

    pub(super) fn write(&mut self, record: &Record) -> io::Result<()> {
        let data = serde_json::to_vec(record)?;
        if data.len() > SLOT_BYTES - HEADER_BYTES {
            return Err(io::Error::new(io::ErrorKind::InvalidData, "Session journal record too large"));
        }
        let mut slot = [0; SLOT_BYTES];
        slot[..2].copy_from_slice(&(data.len() as u16).to_le_bytes());
        slot[2..HEADER_BYTES].copy_from_slice(&Sha256::digest(&data));
        slot[HEADER_BYTES..HEADER_BYTES + data.len()].copy_from_slice(&data);
        // A crash during a write leaves the previous complete slot recoverable.
        self.file.seek(SeekFrom::Start((self.next_slot * SLOT_BYTES) as u64))?;
        self.file.write_all(&slot)?;
        self.file.sync_data()?;
        self.next_slot = 1 - self.next_slot;
        Ok(())
    }

    pub(super) fn read(path: &Path) -> Option<Record> {
        Self::latest(path).map(|(_, record)| record)
    }

    fn latest(path: &Path) -> Option<(usize, Record)> {
        let mut file = File::open(path).ok()?;
        let mut latest: Option<(usize, Record)> = None;
        for index in 0..2 {
            let mut slot = [0; SLOT_BYTES];
            if file.read_exact(&mut slot).is_err() {
                break;
            }
            let len = u16::from_le_bytes([slot[0], slot[1]]) as usize;
            if len == 0 || len > SLOT_BYTES - HEADER_BYTES {
                continue;
            }
            let data = &slot[HEADER_BYTES..HEADER_BYTES + len];
            if Sha256::digest(data).as_slice() != &slot[2..HEADER_BYTES] {
                continue;
            }
            if let Ok(record) = serde_json::from_slice::<Record>(data) {
                if latest.as_ref().map_or(true, |(_, r)| record.sequence > r.sequence) {
                    latest = Some((index, record));
                }
            }
        }
        latest
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn saves_during_delete_sharing_lock_and_recovers_previous_complete_record() {
        let folder = std::env::temp_dir().join(format!("g3-session-{}", uuid::Uuid::new_v4()));
        let mut record = Record {
            event: uuid::Uuid::new_v4().simple().to_string(),
            sequence: 0,
            started: 0,
            elapsed: 0,
            closed: false,
            interrupted: false,
            peer_id: "1".into(),
            kind: "desktop".into(),
            pid: std::process::id(),
            switch_id: None,
        };
        let mut journal = Journal::create(&folder, &record).unwrap();
        let guard = OpenOptions::new()
            .read(true)
            .share_mode(1 | 2) // Existing writer allowed, replacement denied.
            .open(&journal.path)
            .unwrap();
        for i in 1..=12 {
            record.sequence = i;
            journal.write(&record).unwrap();
        }
        let path = journal.path.clone();
        assert_eq!(Journal::read(&path).unwrap().sequence, 12);
        assert_eq!(std::fs::metadata(&path).unwrap().len(), (2 * SLOT_BYTES) as u64);

        journal.file.seek(SeekFrom::Start(0)).unwrap();
        journal.file.write_all(&[0; 128]).unwrap();
        journal.file.sync_data().unwrap();
        assert_eq!(Journal::read(&path).unwrap().sequence, 11);

        drop(guard);
        drop(journal);
        std::fs::remove_file(path).unwrap();
        std::fs::remove_dir(folder).unwrap();
    }
}
