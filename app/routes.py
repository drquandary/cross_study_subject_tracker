from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from pathlib import Path
import csv
import sqlite3
import yaml
from typing import Optional, Tuple, List, Dict, Any
import io
import csv as csvmod
from datetime import datetime, date
try:
    from rapidfuzz import fuzz, process
    USE_RAPIDFUZZ = True
except ImportError:
    import difflib
    USE_RAPIDFUZZ = False

router = APIRouter()


class SampleRequest(BaseModel):
    sample_id: int
    value: float


def _data_csv_path() -> Path:
    return Path(__file__).resolve().parents[1] / 'data' / 'sample_data.csv'


def _lookup_csv(sample_id: int) -> Tuple[Optional[float], int, Optional[float]]:
    csv_file = _data_csv_path()
    if not csv_file.exists():
        return None, 0, None
    total = 0.0
    count = 0
    found_value: Optional[float] = None
    with csv_file.open('r', newline='') as f:
        reader = csv.DictReader(f)
        for row in reader:
            try:
                sid = int(row.get('sample_id', ''))
                val = float(row.get('value', ''))
            except (TypeError, ValueError):
                continue
            count += 1
            total += val
            if sid == sample_id:
                found_value = val
    mean = (total / count) if count else None
    return found_value, count, mean


@router.get('/health')
async def health():
    return {'status': 'ok'}


@router.post('/process')
async def process_data(request: SampleRequest):
    result = request.value * 2
    csv_value, rows, mean = _lookup_csv(request.sample_id)
    response = {
        'sample_id': request.sample_id,
        'result': result,
    }
    if csv_value is not None:
        response['csv_value'] = csv_value
    response['dataset_rows'] = rows
    if mean is not None:
        response['dataset_mean'] = mean
    return response


# -------- Enhanced Subject Tracking System --------

DB_PATH = Path(__file__).resolve().parents[1] / 'data' / 'subjects.db'
RULES_PATH = Path(__file__).resolve().parents[1] / 'data' / 'exclusion_rules.yaml'


def _ensure_db():
    """Initialize database with comprehensive schema."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS subjects (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                dob TEXT,
                email TEXT,
                phone TEXT,
                study_id TEXT NOT NULL,
                enrollment_date TEXT,
                status TEXT DEFAULT 'active',
                demographics TEXT,  -- JSON string
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        
        conn.execute("""
            CREATE TABLE IF NOT EXISTS study_participations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                subject_id INTEGER NOT NULL,
                study_id TEXT NOT NULL,
                enrollment_date TEXT NOT NULL,
                completion_date TEXT,
                status TEXT DEFAULT 'enrolled',
                exclusion_reason TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (subject_id) REFERENCES subjects (id),
                UNIQUE(subject_id, study_id)
            )
        """)
        
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_subjects_email ON subjects(email)
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_subjects_name ON subjects(name)
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_participations_study ON study_participations(study_id)
        """)
        conn.commit()


def _ensure_exclusion_rules():
    """Create default exclusion rules file."""
    if not RULES_PATH.exists():
        default_rules = {
            'exclusion_rules': [
                {
                    'name': 'max_studies_per_subject',
                    'description': 'Maximum number of concurrent studies per subject',
                    'condition': 'active_studies_count > 3',
                    'enabled': True
                },
                {
                    'name': 'cooldown_period',
                    'description': 'Minimum days between study completions',
                    'condition': 'days_since_last_completion < 30',
                    'enabled': True
                },
                {
                    'name': 'age_restriction',
                    'description': 'Age-based exclusions',
                    'condition': 'age < 18 or age > 80',
                    'enabled': False
                },
                {
                    'name': 'study_family_exclusion',
                    'description': 'Exclude if already in related study',
                    'condition': 'has_related_study_participation',
                    'enabled': True
                }
            ],
            'study_families': {
                'neuroimaging': ['fmri_study_a', 'fmri_study_b', 'pet_study_c'],
                'behavioral': ['attention_task', 'memory_task', 'language_task']
            }
        }
        
        RULES_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(RULES_PATH, 'w') as f:
            yaml.dump(default_rules, f, default_flow_style=False)


class Subject(BaseModel):
    name: str
    dob: Optional[str] = None  # ISO date string YYYY-MM-DD
    email: Optional[str] = None
    phone: Optional[str] = None
    study_id: str
    enrollment_date: Optional[str] = None
    demographics: Optional[Dict[str, Any]] = None


class MatchRequest(BaseModel):
    name: str
    dob: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    min_score: float = 0.7
    target_study_id: Optional[str] = None


class ExclusionCheckRequest(BaseModel):
    subject_id: int
    new_study_id: str


def _normalize_name(name: str) -> str:
    """Normalize name for matching."""
    return name.strip().lower().replace('-', ' ').replace('.', '')


def _calculate_similarity(text1: str, text2: str) -> float:
    """Calculate string similarity using rapidfuzz or fallback."""
    if USE_RAPIDFUZZ:
        return fuzz.ratio(text1, text2) / 100.0
    else:
        import difflib
        return difflib.SequenceMatcher(None, text1, text2).ratio()


def _calculate_name_similarity(name1: str, name2: str) -> float:
    """Advanced name similarity using multiple algorithms."""
    if not name1 or not name2:
        return 0.0
    
    n1, n2 = _normalize_name(name1), _normalize_name(name2)
    
    if USE_RAPIDFUZZ:
        # Use multiple rapidfuzz algorithms for better matching
        ratio = fuzz.ratio(n1, n2) / 100.0
        partial = fuzz.partial_ratio(n1, n2) / 100.0
        token_sort = fuzz.token_sort_ratio(n1, n2) / 100.0
        token_set = fuzz.token_set_ratio(n1, n2) / 100.0
        
        # Weighted combination
        return (ratio * 0.4 + partial * 0.2 + token_sort * 0.2 + token_set * 0.2)
    else:
        return _calculate_similarity(n1, n2)


@router.post('/subjects/upsert')
async def upsert_subject(s: Subject) -> Dict[str, Any]:
    """Insert or update a subject with participation tracking."""
    _ensure_db()
    
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        
        # Find existing subject
        existing = None
        if s.email:
            existing = conn.execute("SELECT * FROM subjects WHERE email = ?", (s.email,)).fetchone()
        
        if not existing and s.phone:
            existing = conn.execute("SELECT * FROM subjects WHERE phone = ?", (s.phone,)).fetchone()
        
        if not existing:
            # Look for name + DOB match
            existing = conn.execute(
                "SELECT * FROM subjects WHERE name = ? AND dob = ?",
                (s.name, s.dob)
            ).fetchone()
        
        current_time = datetime.now().isoformat()
        demographics_json = None
        if s.demographics:
            import json
            demographics_json = json.dumps(s.demographics)
        
        if existing:
            # Update existing subject
            conn.execute("""
                UPDATE subjects 
                SET name = ?, dob = ?, email = ?, phone = ?, demographics = ?, updated_at = ?
                WHERE id = ?
            """, (s.name, s.dob, s.email, s.phone, demographics_json, current_time, existing['id']))
            subject_id = existing['id']
            updated = True
        else:
            # Insert new subject
            cursor = conn.execute("""
                INSERT INTO subjects (name, dob, email, phone, study_id, enrollment_date, demographics, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (s.name, s.dob, s.email, s.phone, s.study_id, s.enrollment_date or current_time[:10], 
                  demographics_json, current_time, current_time))
            subject_id = cursor.lastrowid
            updated = False
        
        # Record study participation
        enrollment_date = s.enrollment_date or datetime.now().isoformat()[:10]
        try:
            conn.execute("""
                INSERT INTO study_participations (subject_id, study_id, enrollment_date, status)
                VALUES (?, ?, ?, 'enrolled')
            """, (subject_id, s.study_id, enrollment_date))
        except sqlite3.IntegrityError:
            # Already enrolled in this study
            pass
        
        conn.commit()
        return {
            'subject_id': subject_id, 
            'updated' if updated else 'inserted': True,
            'study_participation_recorded': True
        }


@router.get('/subjects')
async def list_subjects(
    limit: int = 50, 
    offset: int = 0, 
    study_id: Optional[str] = None,
    status: Optional[str] = None
) -> Dict[str, Any]:
    """List subjects with filtering options."""
    _ensure_db()
    
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        
        query = """
            SELECT s.id, s.name, s.dob, s.email, s.phone, s.study_id, s.status,
                   COUNT(sp.id) as participation_count,
                   GROUP_CONCAT(sp.study_id) as all_studies
            FROM subjects s
            LEFT JOIN study_participations sp ON s.id = sp.subject_id
        """
        params = []
        conditions = []
        
        if study_id:
            conditions.append("sp.study_id = ?")
            params.append(study_id)
        
        if status:
            conditions.append("s.status = ?")
            params.append(status)
        
        if conditions:
            query += " WHERE " + " AND ".join(conditions)
        
        query += " GROUP BY s.id ORDER BY s.created_at DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        
        rows = conn.execute(query, params).fetchall()
        
        return {
            'subjects': [dict(r) for r in rows],
            'limit': limit,
            'offset': offset,
            'filters': {'study_id': study_id, 'status': status}
        }


@router.post('/match')
async def match_subject(req: MatchRequest) -> Dict[str, Any]:
    """Enhanced fuzzy matching with rapidfuzz."""
    _ensure_db()
    
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute("""
            SELECT s.id, s.name, s.dob, s.email, s.phone, s.study_id, s.status,
                   COUNT(sp.id) as participation_count,
                   GROUP_CONCAT(sp.study_id) as all_studies
            FROM subjects s
            LEFT JOIN study_participations sp ON s.id = sp.subject_id
            GROUP BY s.id
        """).fetchall()
        
        candidates: List[Dict[str, Any]] = []
        
        # Optionally load exclusion rules config for summary
        rules_config = None
        if req.target_study_id:
            _ensure_exclusion_rules()
            with open(RULES_PATH) as f:
                rules_config = yaml.safe_load(f)

        for row in rows:
            score = 0.0
            factors = []
            
            # Name similarity (primary factor)
            name_sim = _calculate_name_similarity(req.name, row['name'])
            score += name_sim * 0.5
            factors.append({'name_similarity': round(name_sim, 3)})
            
            # Email exact match (high weight)
            if req.email and row['email']:
                if req.email.lower() == row['email'].lower():
                    score += 0.3
                    factors.append({'email_exact_match': True})
                elif req.email.lower().split('@')[0] == row['email'].lower().split('@')[0]:
                    score += 0.15
                    factors.append({'email_username_match': True})
            
            # Phone match
            if req.phone and row['phone']:
                # Normalize phone numbers (remove non-digits)
                req_phone = ''.join(filter(str.isdigit, req.phone))
                row_phone = ''.join(filter(str.isdigit, row['phone']))
                if req_phone == row_phone:
                    score += 0.2
                    factors.append({'phone_exact_match': True})
                elif req_phone[-7:] == row_phone[-7:]:  # Last 7 digits match
                    score += 0.1
                    factors.append({'phone_partial_match': True})
            
            # DOB exact match
            if req.dob and row['dob'] and req.dob == row['dob']:
                score += 0.15
                factors.append({'dob_exact_match': True})
            
            # Only include candidates above minimum score
            if score >= req.min_score:
                item = {
                    'subject': dict(row),
                    'match_score': round(score, 3),
                    'match_factors': factors,
                    'confidence': 'high' if score >= 0.9 else 'medium' if score >= 0.75 else 'low'
                }
                # Add exclusion summary when target study provided
                if req.target_study_id and rules_config:
                    exclusion_summary = _exclusion_summary_for_match(row, req.target_study_id, rules_config)
                    item['exclusion_summary'] = exclusion_summary
                candidates.append(item)
        
        # Sort by score
        candidates.sort(key=lambda x: x['match_score'], reverse=True)
        
        return {
            'query': req.model_dump(),
            'matches': candidates[:10],  # Return top 10 matches
            'total_candidates': len(candidates),
            'matching_algorithm': 'rapidfuzz' if USE_RAPIDFUZZ else 'difflib'
        }


def _exclusion_summary_for_match(row: sqlite3.Row, target_study_id: str, rules_config: Dict[str, Any]) -> Dict[str, Any]:
    """Lightweight exclusion summary based on study families and participation count."""
    reasons: List[Dict[str, str]] = []
    eligible = True
    # Parse participation history list
    all_studies = set((row['all_studies'] or '').split(',')) if row['all_studies'] else set()
    # Rule: study_family_exclusion
    for family_name, family_studies in (rules_config.get('study_families') or {}).items():
        if target_study_id in family_studies:
            if any(s in all_studies for s in family_studies):
                reasons.append({'rule': 'study_family_exclusion', 'family': family_name})
                eligible = False
                break
    # Rule: max_studies_per_subject (active count approximation)
    try:
        active_count = int(row['participation_count'] or 0)
    except Exception:
        active_count = 0
    if active_count >= 3:
        reasons.append({'rule': 'max_studies_per_subject', 'detail': f'active={active_count}'})
        eligible = False
    return {'eligible': eligible, 'reasons': reasons}


class ImportCsvRequest(BaseModel):
    csv: str  # CSV content with headers name,dob,email,phone,study_id


@router.post('/subjects/import-csv')
async def import_subjects_csv(req: ImportCsvRequest) -> Dict[str, Any]:
    """Bulk import subjects from CSV content."""
    _ensure_db()
    reader = csvmod.DictReader(io.StringIO(req.csv))
    required = {'name', 'study_id'}
    if not required.issubset(set([h.lower() for h in reader.fieldnames or []])):
        raise HTTPException(status_code=400, detail='CSV must include at least name and study_id headers')
    inserted = 0
    with sqlite3.connect(DB_PATH) as conn:
        for row in reader:
            name = row.get('name')
            study_id = row.get('study_id')
            if not name or not study_id:
                continue
            conn.execute(
                """
                INSERT INTO subjects (name, dob, email, phone, study_id, enrollment_date, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
                """,
                (
                    row.get('name'), row.get('dob'), row.get('email'), row.get('phone'),
                    row.get('study_id'), row.get('enrollment_date') or datetime.now().isoformat()[:10]
                ),
            )
            inserted += 1
        conn.commit()
    return {'inserted': inserted}


@router.post('/check-exclusion')
async def check_exclusion(req: ExclusionCheckRequest) -> Dict[str, Any]:
    """Check if subject should be excluded from new study."""
    _ensure_db()
    _ensure_exclusion_rules()
    
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        
        # Get subject details
        subject = conn.execute(
            "SELECT * FROM subjects WHERE id = ?", (req.subject_id,)
        ).fetchone()
        
        if not subject:
            raise HTTPException(status_code=404, detail="Subject not found")
        
        # Get all participations
        participations = conn.execute("""
            SELECT * FROM study_participations 
            WHERE subject_id = ? 
            ORDER BY enrollment_date DESC
        """, (req.subject_id,)).fetchall()
        
        # Load exclusion rules
        with open(RULES_PATH) as f:
            rules_config = yaml.safe_load(f)
        
        exclusions = []
        warnings = []
        
        # Check each rule
        for rule in rules_config.get('exclusion_rules', []):
            if not rule.get('enabled', True):
                continue
                
            rule_name = rule['name']
            
            if rule_name == 'max_studies_per_subject':
                active_count = sum(1 for p in participations if p['status'] == 'enrolled')
                if active_count >= 3:
                    exclusions.append({
                        'rule': rule_name,
                        'reason': f'Subject has {active_count} active studies (max: 3)',
                        'severity': 'high'
                    })
            
            elif rule_name == 'cooldown_period':
                recent_completions = [
                    p for p in participations 
                    if p['completion_date'] and p['status'] == 'completed'
                ]
                if recent_completions:
                    from datetime import datetime, timedelta
                    latest_completion = max(recent_completions, key=lambda x: x['completion_date'])
                    completion_date = datetime.fromisoformat(latest_completion['completion_date'])
                    days_since = (datetime.now() - completion_date).days
                    
                    if days_since < 30:
                        exclusions.append({
                            'rule': rule_name,
                            'reason': f'Only {days_since} days since last completion (min: 30)',
                            'severity': 'medium'
                        })
            
            elif rule_name == 'study_family_exclusion':
                study_families = rules_config.get('study_families', {})
                current_studies = {p['study_id'] for p in participations if p['status'] == 'enrolled'}
                
                for family_name, family_studies in study_families.items():
                    if req.new_study_id in family_studies:
                        if any(study in current_studies for study in family_studies):
                            exclusions.append({
                                'rule': rule_name,
                                'reason': f'Already enrolled in related study from {family_name} family',
                                'severity': 'high'
                            })
        
        # Generate recommendations
        recommendations = []
        if not exclusions:
            recommendations.append("Subject is eligible for enrollment")
        else:
            high_severity = any(e['severity'] == 'high' for e in exclusions)
            if high_severity:
                recommendations.append("EXCLUDE: High severity exclusion criteria met")
            else:
                recommendations.append("CAUTION: Review exclusion criteria before enrollment")
        
        return {
            'subject_id': req.subject_id,
            'new_study_id': req.new_study_id,
            'eligible': len(exclusions) == 0,
            'exclusions': exclusions,
            'warnings': warnings,
            'recommendations': recommendations,
            'participation_history': [dict(p) for p in participations]
        }


@router.get('/studies/{study_id}/participants')
async def get_study_participants(study_id: str) -> Dict[str, Any]:
    """Get all participants for a specific study."""
    _ensure_db()
    
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        
        participants = conn.execute("""
            SELECT s.id, s.name, s.email, s.status,
                   sp.enrollment_date, sp.completion_date, sp.status as participation_status,
                   sp.exclusion_reason
            FROM subjects s
            JOIN study_participations sp ON s.id = sp.subject_id
            WHERE sp.study_id = ?
            ORDER BY sp.enrollment_date DESC
        """, (study_id,)).fetchall()
        
        # Get summary statistics
        total = len(participants)
        enrolled = sum(1 for p in participants if p['participation_status'] == 'enrolled')
        completed = sum(1 for p in participants if p['participation_status'] == 'completed')
        excluded = sum(1 for p in participants if p['participation_status'] == 'excluded')
        
        return {
            'study_id': study_id,
            'participants': [dict(p) for p in participants],
            'summary': {
                'total': total,
                'enrolled': enrolled,
                'completed': completed,
                'excluded': excluded
            }
        }


@router.get('/subjects/{subject_id}/participation-map')
async def get_participation_map(subject_id: int) -> Dict[str, Any]:
    """Get detailed participation history for visualization."""
    _ensure_db()
    
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        
        subject = conn.execute("SELECT * FROM subjects WHERE id = ?", (subject_id,)).fetchone()
        if not subject:
            raise HTTPException(status_code=404, detail="Subject not found")
        
        participations = conn.execute("""
            SELECT * FROM study_participations 
            WHERE subject_id = ?
            ORDER BY enrollment_date
        """, (subject_id,)).fetchall()
        
        # Create timeline visualization data
        timeline = []
        for p in participations:
            timeline.append({
                'study_id': p['study_id'],
                'start_date': p['enrollment_date'],
                'end_date': p['completion_date'],
                'status': p['status'],
                'duration_days': None  # Could calculate if completion_date exists
            })
        
        return {
            'subject': dict(subject),
            'participation_timeline': timeline,
            'total_studies': len(participations),
            'active_studies': sum(1 for p in participations if p['status'] == 'enrolled')
        }
