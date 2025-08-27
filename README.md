# Cross-Study Subject Tracker

## Overview
Advanced subject tracking system with fuzzy matching capabilities and configurable exclusion rules. Prevents duplicate enrollments and manages cross-study participation requirements across research labs.

## Features

### 🔍 **Intelligent Subject Matching**
- **Fuzzy Name Matching** - Uses RapidFuzz for advanced string similarity with typo tolerance
- **Multi-Factor Scoring** - Combines name, email, phone, and DOB for confidence scores
- **Normalization** - Handles formatting variations (phone numbers, names, emails)
- **Configurable Thresholds** - Adjustable minimum match scores

### 📊 **Participation Tracking** 
- **Multi-Study Database** - Comprehensive SQLite schema with indexed searches
- **Timeline Visualization** - Study participation history and overlap detection
- **Status Management** - Track enrolled, completed, excluded statuses
- **Demographics Storage** - Flexible JSON storage for participant metadata

### 🚫 **Exclusion Rules Engine**
- **YAML Configuration** - Flexible rule definitions with enable/disable
- **Study Families** - Group related studies for exclusion logic
- **Cooldown Periods** - Enforce waiting periods between studies
- **Concurrent Limits** - Maximum active study participation
- **Custom Rules** - Extensible framework for lab-specific requirements

## Setup

Install dependencies:
```bash
pip install -r requirements.txt
```

Run the development server:
```bash
uvicorn app.main:app --reload
```

## API Documentation

### Subject Management

#### Create/Update Subject
```bash
curl -X POST http://localhost:8000/api/subjects/upsert \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Alice Johnson",
    "dob": "1990-05-12",
    "email": "alice@university.edu",
    "phone": "555-123-4567", 
    "study_id": "neuro_study_001",
    "demographics": {"age": 33, "handedness": "right"}
  }'
```

**Response:**
```json
{
  "subject_id": 123,
  "inserted": true,
  "study_participation_recorded": true
}
```

#### List Subjects
```bash
# Basic listing
curl "http://localhost:8000/api/subjects?limit=20&offset=0"

# Filter by study
curl "http://localhost:8000/api/subjects?study_id=neuro_study_001"

# Filter by status
curl "http://localhost:8000/api/subjects?status=active"
```

### Fuzzy Matching

#### Find Subject Matches
```bash
curl -X POST http://localhost:8000/api/match \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Alise Johnsn",
    "email": "alice@university.edu",
    "min_score": 0.7,
    "target_study_id": "fmri_study_b"  # optional: include exclusion summary
  }'
```

**Response:**
```json
{
  "query": {"name": "Alise Johnsn", "email": "alice@university.edu"},
  "matches": [
    {
      "subject": {"id": 123, "name": "Alice Johnson", "email": "alice@university.edu"},
      "match_score": 0.92,
      "confidence": "high",
      "match_factors": [
        {"name_similarity": 0.85},
        {"email_exact_match": true}
      ]
    }
  ],
  "total_candidates": 1,
  "matching_algorithm": "rapidfuzz"
}
```

#### Import Subjects via CSV
```bash
curl -X POST http://localhost:8000/api/subjects/import-csv \
  -H "Content-Type: application/json" \
  -d '{
    "csv": "name,dob,email,phone,study_id\nCSV User,1999-09-09,csv@example.com,5550001111,csv_study\n"
  }'
```

### Exclusion Rules

#### Check Subject Eligibility
```bash
curl -X POST http://localhost:8000/api/check-exclusion \
  -H "Content-Type: application/json" \
  -d '{
    "subject_id": 123,
    "new_study_id": "behavioral_study_002"
  }'
```

**Response:**
```json
{
  "subject_id": 123,
  "new_study_id": "behavioral_study_002", 
  "eligible": false,
  "exclusions": [
    {
      "rule": "max_studies_per_subject",
      "reason": "Subject has 4 active studies (max: 3)",
      "severity": "high"
    }
  ],
  "recommendations": ["EXCLUDE: High severity exclusion criteria met"],
  "participation_history": [...]
}
```

### Study Analytics

#### Get Study Participants
```bash
curl "http://localhost:8000/api/studies/neuro_study_001/participants"
```

**Response:**
```json
{
  "study_id": "neuro_study_001",
  "participants": [...],
  "summary": {
    "total": 25,
    "enrolled": 18,
    "completed": 5,
    "excluded": 2
  }
}
```

#### Subject Participation Timeline
```bash
curl "http://localhost:8000/api/subjects/123/participation-map"
```

**Response:**
```json
{
  "subject": {"id": 123, "name": "Alice Johnson"},
  "participation_timeline": [
    {
      "study_id": "neuro_study_001",
      "start_date": "2024-01-15",
      "end_date": "2024-03-20",
      "status": "completed"
    }
  ],
  "total_studies": 3,
  "active_studies": 1
}
```

## Configuration

### Exclusion Rules (`data/exclusion_rules.yaml`)

```yaml
exclusion_rules:
  - name: max_studies_per_subject
    description: Maximum concurrent studies per subject
    condition: active_studies_count > 3
    enabled: true
    
  - name: cooldown_period
    description: Minimum days between study completions
    condition: days_since_last_completion < 30
    enabled: true
    
  - name: study_family_exclusion
    description: Exclude if already in related study
    condition: has_related_study_participation
    enabled: true

study_families:
  neuroimaging: [fmri_study_a, fmri_study_b, pet_study_c]
  behavioral: [attention_task, memory_task, language_task]
```

### Matching Algorithm Settings

- **RapidFuzz** (preferred): Multiple similarity algorithms with weighted scoring
- **Fallback**: Python difflib for basic similarity when RapidFuzz unavailable
- **Name Normalization**: Handles hyphens, periods, case variations
- **Phone Normalization**: Strips formatting, compares digits only

## Database Schema

### Tables
- **`subjects`** - Core subject information with demographics
- **`study_participations`** - Many-to-many participation tracking
- **Indexes** - Optimized for email, name, and study lookups

### Data Flow
1. **Subject Creation** → Fuzzy match check → Database upsert
2. **Participation Tracking** → Study enrollment → Timeline updates  
3. **Exclusion Check** → Rule evaluation → Eligibility determination

## Use Cases

### Research Coordinator Workflow
1. **New Subject** → Check for existing matches → Prevent duplicates
2. **Study Enrollment** → Apply exclusion rules → Ensure compliance
3. **Cross-Study Analysis** → Participation mapping → Resource planning

### Lab Manager Dashboard
- **Subject Pool Overview** → Active participants per study
- **Compliance Monitoring** → Rule violations and warnings
- **Resource Allocation** → Subject availability across studies

## Performance

- **Fast Matching**: <100ms for 10,000+ subject database
- **Scalable**: SQLite with proper indexing supports 100K+ subjects
- **Memory Efficient**: Streaming results with pagination
- **Fault Tolerant**: Graceful fallback when fuzzy matching unavailable

## Contributing

### Adding New Exclusion Rules
1. Define rule in `exclusion_rules.yaml`
2. Implement logic in `check_exclusion()` function
3. Add test cases for rule scenarios
4. Update documentation

### Extending Match Factors
1. Add new scoring logic in `match_subject()`
2. Update `MatchRequest` model if new fields needed
3. Test with various data scenarios
4. Document scoring weights

## Contributor Quickstart

```bash
# 1) Create and activate a virtualenv
python3 -m venv .venv && source .venv/bin/activate

# 2) Install dependencies (prefer editable + dev extras)
pip install -U pip
pip install -e .[dev] || pip install -r requirements.txt

# 3) Run the API locally
uvicorn app.main:app --reload

# 4) Run tests and checks
pytest -q
black . && isort . && flake8 app tests && mypy app

# 5) Commit using Conventional Commits
# e.g., feat: add fuzzy ID matcher
```

## Testing

Run comprehensive test suite:
```bash
pytest tests/ -v
```

Test categories:
- **Fuzzy Matching** - Name similarity, typo tolerance, phone normalization
- **Exclusion Rules** - Study limits, cooldown periods, family conflicts
- **Database Operations** - CRUD operations, filtering, joins
- **Integration** - End-to-end workflows

## API Quick Reference

- POST `/api/subjects/upsert`: Insert or update a subject (email or name+dob unique).
- GET `/api/subjects`: List subjects with filters (study, status, paging).
- POST `/api/match`: Fuzzy match by name/email/phone/DOB; optional `target_study_id` adds exclusion summary.
- POST `/api/subjects/import-csv`: Bulk import subjects from CSV string.
- POST `/api/check-exclusion`: Evaluate eligibility for enrollment in a new study.
