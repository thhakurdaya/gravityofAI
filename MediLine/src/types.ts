export type DocumentKind =
  | 'prescription'
  | 'lab_report'
  | 'medicine_photo'
  | 'discharge_summary'
  | 'bill'
  | 'other';

export type OcrStatus = 'processing' | 'done' | 'needs_text' | 'failed';

export type DocumentSource = 'camera' | 'library' | 'file' | 'text' | 'demo';

export type MedicineForm = 'tablet' | 'capsule' | 'syrup' | 'injection' | 'other';

export type FoodRelation =
  | 'before_food'
  | 'with_food'
  | 'after_food'
  | 'empty_stomach'
  | 'any';

export type Severity = 'info' | 'caution' | 'urgent_review';

export type TestOrderStatus = 'advised' | 'booked' | 'completed';

export type ReviewStatus = 'upcoming' | 'completed' | 'cancelled';

export type OcrScript = 'latin' | 'devanagari';

export interface DocumentRecord {
  id: string;
  title: string;
  kind: DocumentKind;
  fileUri: string | null;
  fileName: string | null;
  mimeType: string | null;
  fileSize: number | null;
  source: DocumentSource;
  docDate: string | null;
  facility: string | null;
  doctorName: string | null;
  ocrText: string;
  ocrStatus: OcrStatus;
  ocrEngine: string | null;
  ocrNote: string | null;
  extraction: ExtractionResult | null;
  confirmed: boolean;
  createdAt: string;
  updatedAt: string;
}

export interface CandidateMedicine {
  tempId: string;
  name: string;
  genericName: string | null;
  drugKey: string | null;
  form: MedicineForm;
  strength: string;
  dose: string;
  unitsPerDose: number;
  frequencyLabel: string;
  times: string[];
  daysOfWeek: number[];
  asNeeded: boolean;
  foodRelation: FoodRelation;
  durationDays: number | null;
  instructions: string;
  confidence: number;
  matched: boolean;
  sourceLine: string;
}

export interface LabResult {
  testName: string;
  biomarkerKey: string | null;
  value: string;
  numericValue: number | null;
  unit: string | null;
  referenceRange: string | null;
  flag: 'high' | 'low' | 'normal' | 'unknown';
  explanation: string;
  whyItMatters: string;
  questionForDoctor: string;
}

export interface CandidateTest {
  testKey: string | null;
  name: string;
  reason: string;
  confidence: number;
}

export interface ExtractionResult {
  kind: DocumentKind;
  title: string;
  docDate: string | null;
  doctorName: string | null;
  facility: string | null;
  patientName: string | null;
  medicines: CandidateMedicine[];
  tests: CandidateTest[];
  reviewDate: string | null;
  reviewAfterDays: number | null;
  reviewNote: string | null;
  labResults: LabResult[];
  advice: string[];
  summary: string[];
  warnings: string[];
  engine: string;
  confidence: number;
}

export interface Medicine {
  id: string;
  name: string;
  genericName: string;
  drugKey: string | null;
  form: MedicineForm;
  strength: string;
  dose: string;
  unitsPerDose: number;
  frequencyLabel: string;
  times: string[];
  daysOfWeek: number[];
  asNeeded: boolean;
  foodRelation: FoodRelation;
  courseStart: string;
  courseEnd: string | null;
  active: boolean;
  stockUnits: number;
  lowStockThreshold: number;
  instructions: string;
  isRx: boolean;
  sourceDocumentId: string | null;
  createdAt: string;
  updatedAt: string;
}

export type MedicineDraft = Omit<Medicine, 'id' | 'createdAt' | 'updatedAt'>;

export type DoseLogStatus = 'taken' | 'skipped';

export interface DoseLog {
  id: string;
  medicineId: string;
  scheduledDate: string;
  scheduledTime: string;
  status: DoseLogStatus;
  takenAt: string | null;
}

export type ScheduleStatus = 'taken' | 'skipped' | 'upcoming' | 'due' | 'overdue' | 'missed';

export interface ScheduledDose {
  medicine: Medicine;
  time: string;
  date: string;
  status: ScheduleStatus;
  log: DoseLog | null;
}

export interface Visit {
  id: string;
  doctorName: string;
  specialty: string;
  facility: string;
  visitDate: string;
  reason: string;
  summary: string;
  advice: string[];
  testsAdvised: string[];
  nextReviewDate: string | null;
  audioUri: string | null;
  audioDurationSec: number | null;
  consentConfirmed: boolean;
  createdAt: string;
}

export type VisitDraft = Omit<Visit, 'id' | 'createdAt'>;

export interface Review {
  id: string;
  doctorName: string;
  specialty: string;
  facility: string;
  dueDate: string;
  reason: string;
  notes: string;
  status: ReviewStatus;
  createdAt: string;
  completedAt: string | null;
}

export type ReviewDraft = Omit<Review, 'id' | 'createdAt' | 'completedAt'>;

export interface TestOrder {
  id: string;
  name: string;
  testKey: string | null;
  reason: string;
  prescribedBy: string;
  prescribedDate: string;
  dueDate: string | null;
  status: TestOrderStatus;
  selectedOfferKey: string | null;
  createdAt: string;
}

export type TestOrderDraft = Omit<TestOrder, 'id' | 'createdAt'>;

export type SettingKey =
  | 'profile_name'
  | 'ocr_script'
  | 'demo_loaded'
  | 'scheduled_notification_ids'
  | 'reminder_sync_at';

export interface AppSettings {
  profileName: string;
  ocrScript: OcrScript;
  demoLoaded: boolean;
  scheduledNotificationIds: string[];
  reminderSyncAt: string | null;
}

/* ---------- Clinical knowledge base types ---------- */

export interface DrugFoodTiming {
  label: string;
  detail: string;
  orderHint?: string;
}

export interface DrugMonograph {
  key: string;
  genericName: string;
  indianBrands: string[];
  drugClass: string;
  summary: string;
  defaultFoodRelation: FoodRelation;
  defaultTimes: string[];
  foodTiming: DrugFoodTiming;
  practicalTips: string[];
  avoidWithFood: string[];
  source: string;
}

export interface InteractionRule {
  id: string;
  drugKeys: [string, string];
  severity: Severity;
  title: string;
  effect: string;
  whatYouCanDo: string;
  separationHours?: number;
  source: string;
}

export interface Biomarker {
  key: string;
  name: string;
  aliases: string[];
  unit: string;
  normalLow: number | null;
  normalHigh: number | null;
  explanation: string;
  whyItMatters: string;
  questionForDoctor: string;
  source: string;
}

export interface Remedy {
  id: string;
  title: string;
  indication: string;
  preparation: string;
  cautions: string[];
  relevantDrugKeys: string[];
  reviewStatus: 'approved' | 'pending';
  reviewedBy: {
    name: string;
    qualification: string;
    registrationNumber: string;
    council: string;
    reviewedOn: string;
  } | null;
  sources: string[];
}

export interface DiagnosticTest {
  key: string;
  name: string;
  shortName: string;
  aliases: string[];
  whatItChecks: string;
  whyAdvised: string;
  sample: string;
  preparation: string;
}

export interface LabOffer {
  id: string;
  labSlug: string;
  labName: string;
  testKey: string;
  priceInr: number;
  mrpInr: number;
  homeCollection: boolean;
  reportTime: string;
  turnaroundHours: number;
  includes: string[];
  url: string;
  note: string;
}

export interface DiagnosticLab {
  slug: string;
  name: string;
  url: string;
  homeCollection: boolean;
  reportTime: string;
  turnaroundHours: number;
  multiplier: number;
  note: string;
}

export interface SourceRef {
  title: string;
  publisher: string;
  year: string;
  note: string;
}

/* ---------- Timeline ---------- */

export type TimelineKind =
  | 'visit'
  | 'review_upcoming'
  | 'review_completed'
  | 'test_advised'
  | 'test_completed'
  | 'document';

export interface TimelineEntry {
  id: string;
  kind: TimelineKind;
  date: string;
  title: string;
  subtitle: string;
  detail?: string;
  tags?: string[];
  href?: string;
  recording?: boolean;
}
