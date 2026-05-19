#!/usr/bin/env python3
"""
DICOM PHI redactor — DICOM PS3.15 Annex E Basic Application Confidentiality Profile.

Removes patient/institution/physician identifying tags from DICOM files.
Pixel data and study identifiers (UIDs) are preserved.

Input: JSON on stdin {"folder": "<path>"}
Output: NDJSON events on stdout
"""

import json
import sys
from pathlib import Path

try:
    from pydicom import dcmread
    from pydicom.dataset import Dataset
    from pydicom.uid import generate_uid
except ImportError:
    sys.stdout.write(json.dumps({
        "type": "error",
        "message": "Brak modułu pydicom. Zainstaluj: /opt/homebrew/bin/pip3 install pydicom"
    }) + "\n")
    sys.exit(1)


# DICOM PS3.15 Annex E — Basic Application Confidentiality Profile.
# Tagi do usunięcia (X) — patient identification, institution, physician, dates of birth.
# Wybór core tagów; pełna lista profilu obejmuje >150 tagów ale wiele jest rzadkich.
PHI_TAGS = [
    # Patient
    (0x0010, 0x0010),  # PatientName
    (0x0010, 0x0020),  # PatientID
    (0x0010, 0x0021),  # IssuerOfPatientID
    (0x0010, 0x0030),  # PatientBirthDate
    (0x0010, 0x0032),  # PatientBirthTime
    (0x0010, 0x0040),  # PatientSex
    (0x0010, 0x1000),  # OtherPatientIDs
    (0x0010, 0x1001),  # OtherPatientNames
    (0x0010, 0x1002),  # OtherPatientIDsSequence
    (0x0010, 0x1005),  # PatientBirthName
    (0x0010, 0x1010),  # PatientAge
    (0x0010, 0x1020),  # PatientSize
    (0x0010, 0x1030),  # PatientWeight
    (0x0010, 0x1040),  # PatientAddress
    (0x0010, 0x1060),  # PatientMotherBirthName
    (0x0010, 0x1080),  # MilitaryRank
    (0x0010, 0x1081),  # BranchOfService
    (0x0010, 0x1090),  # MedicalRecordLocator
    (0x0010, 0x2000),  # MedicalAlerts
    (0x0010, 0x2110),  # Allergies
    (0x0010, 0x2150),  # CountryOfResidence
    (0x0010, 0x2152),  # RegionOfResidence
    (0x0010, 0x2154),  # PatientTelephoneNumbers
    (0x0010, 0x2160),  # EthnicGroup
    (0x0010, 0x2180),  # Occupation
    (0x0010, 0x21A0),  # SmokingStatus
    (0x0010, 0x21B0),  # AdditionalPatientHistory
    (0x0010, 0x21C0),  # PregnancyStatus
    (0x0010, 0x21D0),  # LastMenstrualDate
    (0x0010, 0x21F0),  # PatientReligiousPreference
    (0x0010, 0x2203),  # PatientSexNeutered
    (0x0010, 0x4000),  # PatientComments
    (0x0038, 0x0010),  # AdmissionID
    (0x0038, 0x0011),  # IssuerOfAdmissionID
    (0x0038, 0x0020),  # AdmittingDate
    (0x0038, 0x0021),  # AdmittingTime
    (0x0038, 0x0040),  # DischargeDiagnosisDescription
    (0x0038, 0x0050),  # SpecialNeeds
    (0x0038, 0x0300),  # CurrentPatientLocation
    (0x0038, 0x0400),  # PatientInstitutionResidence
    (0x0038, 0x0500),  # PatientState
    (0x0038, 0x4000),  # VisitComments
    # Institution / Physician / Operator
    (0x0008, 0x0080),  # InstitutionName
    (0x0008, 0x0081),  # InstitutionAddress
    (0x0008, 0x0082),  # InstitutionCodeSequence
    (0x0008, 0x0090),  # ReferringPhysicianName
    (0x0008, 0x0092),  # ReferringPhysicianAddress
    (0x0008, 0x0094),  # ReferringPhysicianTelephoneNumbers
    (0x0008, 0x0096),  # ReferringPhysicianIdentificationSequence
    (0x0008, 0x1010),  # StationName
    (0x0008, 0x1040),  # InstitutionalDepartmentName
    (0x0008, 0x1048),  # PhysiciansOfRecord
    (0x0008, 0x1049),  # PhysiciansOfRecordIdentificationSequence
    (0x0008, 0x1050),  # PerformingPhysicianName
    (0x0008, 0x1052),  # PerformingPhysicianIdentificationSequence
    (0x0008, 0x1060),  # NameOfPhysiciansReadingStudy
    (0x0008, 0x1062),  # PhysiciansReadingStudyIdentificationSequence
    (0x0008, 0x1070),  # OperatorsName
    (0x0008, 0x1072),  # OperatorIdentificationSequence
    (0x0008, 0x1080),  # AdmittingDiagnosesDescription
    (0x0008, 0x1084),  # AdmittingDiagnosesCodeSequence
    # Study / Series identification (PHI)
    (0x0008, 0x0050),  # AccessionNumber
    (0x0008, 0x0051),  # IssuerOfAccessionNumberSequence
    (0x0020, 0x4000),  # ImageComments
    (0x0032, 0x1032),  # RequestingPhysician
    (0x0032, 0x1033),  # RequestingService
    (0x0032, 0x1060),  # RequestedProcedureDescription
    (0x0032, 0x4000),  # StudyComments
    (0x0040, 0x0006),  # ScheduledPerformingPhysicianName
    (0x0040, 0x0007),  # ScheduledProcedureStepDescription
    (0x0040, 0x0009),  # ScheduledProcedureStepID
    (0x0040, 0x0011),  # ScheduledProcedureStepLocation
    (0x0040, 0x0241),  # PerformedStationAETitle
    (0x0040, 0x0242),  # PerformedStationName
    (0x0040, 0x0243),  # PerformedLocation
    (0x0040, 0x0253),  # PerformedProcedureStepID
    (0x0040, 0x0254),  # PerformedProcedureStepDescription
    (0x0040, 0x0275),  # RequestAttributesSequence
    (0x0040, 0x1001),  # RequestedProcedureID
    (0x0040, 0x1002),  # ReasonForTheRequestedProcedure
    (0x0040, 0x1004),  # PatientTransportArrangements
    (0x0040, 0x1005),  # RequestedProcedureLocation
    (0x0040, 0x1010),  # NamesOfIntendedRecipientsOfResults
    (0x0040, 0x1400),  # RequestedProcedureComments
    (0x0040, 0x2001),  # ReasonForTheImagingServiceRequest
    (0x0040, 0x2008),  # OrderEnteredBy
    (0x0040, 0x2009),  # OrderEntererLocation
    (0x0040, 0x2010),  # OrderCallbackPhoneNumber
    (0x0040, 0x2400),  # ImagingServiceRequestComments
    (0x0040, 0x3001),  # ConfidentialityConstraintOnPatientDataDescription
]


def emit(event):
    sys.stdout.write(json.dumps(event, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def is_dicom(path: Path) -> bool:
    try:
        if path.is_dir():
            return False
        with open(path, "rb") as f:
            f.seek(128)
            return f.read(4) == b"DICM"
    except Exception:
        return False


# DICOM standard UID prefix — te UIDy są spod normy (SOPClassUID itp.),
# nie identyfikują źródła PHI. NIE remapować.
STANDARD_UID_PREFIX = "1.2.840.10008."


def redact_dataset(ds: Dataset, uid_map: dict) -> tuple:
    """Zwraca (removed_tag_count, remapped_uid_count)."""
    removed = 0
    remapped = 0
    for tag in PHI_TAGS:
        if tag in ds:
            del ds[tag]
            removed += 1
    try:
        ds.remove_private_tags()
    except Exception:
        pass
    # Remap UIDs (zachowanie spójności w obrębie batchu przez wspólny uid_map).
    for elem in ds:
        if elem.VR == "UI" and elem.value:
            val = str(elem.value)
            if not val.startswith(STANDARD_UID_PREFIX):
                if val not in uid_map:
                    uid_map[val] = generate_uid()
                elem.value = uid_map[val]
                remapped += 1
        elif elem.VR == "SQ" and elem.value:
            for item in elem.value:
                sub_removed, sub_remapped = redact_dataset(item, uid_map)
                removed += sub_removed
                remapped += sub_remapped
    return removed, remapped


def main():
    payload = json.loads(sys.stdin.read())
    folder = Path(payload["folder"])
    if not folder.is_dir():
        emit({"type": "error", "message": f"Nie ma takiego folderu: {folder}"})
        return

    redacted_dir = folder / "redacted"

    # Rekursywne skanowanie — typowe zrzuty CD radiologa mają pliki w podkatalogach.
    # Pomijamy nasz własny `redacted/` żeby nie redagować ponownie wyników.
    files = []
    for p in folder.rglob("*"):
        if not p.is_file():
            continue
        if redacted_dir in p.parents:
            continue
        if p.stem.endswith("_redacted"):
            continue
        if p.name == ".DS_Store" or p.name == "DICOMDIR":
            continue
        if is_dicom(p):
            files.append(p)
    files.sort()

    emit({"type": "dicom_start", "count": len(files)})

    if not files:
        emit({"type": "dicom_done"})
        return

    redacted_dir.mkdir(exist_ok=True)

    # Wspólna mapa UID dla całego batchu — pliki tej samej serii zachowają
    # zgodne (choć nowe) StudyInstanceUID/SeriesInstanceUID itd.
    uid_map: dict = {}

    for src in files:
        # zachowaj strukturę podfolderów wewnątrz redacted/
        rel = src.relative_to(folder)
        ext = src.suffix if src.suffix else ".dcm"
        rel_stem = rel.with_suffix("")
        dst = redacted_dir / f"{rel_stem}_redacted{ext}"
        dst.parent.mkdir(parents=True, exist_ok=True)
        try:
            ds = dcmread(str(src), force=True)
            removed, remapped = redact_dataset(ds, uid_map)
            # Zaktualizuj też file meta info (jeśli istnieje) — MediaStorageSOPInstanceUID itp.
            if hasattr(ds, "file_meta") and ds.file_meta is not None:
                fm_removed, fm_remapped = redact_dataset(ds.file_meta, uid_map)
                remapped += fm_remapped
            ds.save_as(str(dst), little_endian=True, implicit_vr=False)
            emit({
                "type": "dicom_file",
                "name": str(rel),
                "output": str(dst.relative_to(folder)),
                "tags_removed": removed,
                "uids_remapped": remapped,
            })
        except Exception as e:
            emit({"type": "dicom_file_error", "name": str(rel), "error": str(e)})

    emit({"type": "dicom_done"})


if __name__ == "__main__":
    main()
