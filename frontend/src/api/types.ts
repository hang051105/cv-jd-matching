// DTO projections from app/schemas/workflow.py and Phase 8–11 JSON snapshots.
export type Role = 'ADMIN' | 'RECRUITER';
export interface User { id: string; name: string; email: string; company_id: string | null; role: Role; account_status: 'PENDING' | 'APPROVED' | 'DISABLED' | 'REJECTED'; must_change_password?:boolean; is_primary_recruiter?:boolean }
export interface Job { id: string; job_code?:string|null; title: string; company_id: string; created_by?:string; created_by_name?:string|null; status: 'OPEN' | 'CLOSED'; public_slug: string; active_version_id: string | null; created_at: string; ranking_ready: boolean; workflow_error?: {code: string} | null }
export interface Evidence { document_id: string; text: string; start: number; end: number; section?: string | null; page?: number | null; block_id?: string | null; source_parent_id?:string|null }
export interface SemanticSuggestion {concept_id:string;canonical:string;entity_type:string;similarity:number;model:string;taxonomy_version:string}
export interface Mention { id: string; entity_type: string; surface: string; concept_id: string | null; canonical_name: string | null; normalization_method: string; normalization_score?: number | null; assertion?:string; evidence: Evidence;semantic_suggestions?:SemanticSuggestion[] }
export type Importance = 'HIGH' | 'NORMAL' | 'LOW';
export type Category = 'technical' | 'experience' | 'education' | 'soft_skill' | 'language' | 'certification';
export interface Atom { resolution_status?:string|null; reviewed_by?:string|null; reviewed_at?:string|null; review_fingerprint?:string|null;selected_concept_id?:string|null }
export interface Atom { skill_duration?:Numeric|null; unsupported_scope?:string|null }
export interface Numeric { comparator: 'EQ' | 'GT' | 'GTE' | 'LT' | 'LTE' | 'BETWEEN'; value: number; upper_value: number | null; unit: string | null; comparator_inferred?:boolean }
export interface Atom { id: string; category: Category; mention_ids: string[]; qualifier: string; numeric_constraint: Numeric | null; experience_constraint: { duration: Numeric; role_mention_id: string | null; industry_mention_id: string | null } | null; evidence: Evidence[] }
export interface Expression { type: 'ATOM' | 'ALL_OF' | 'ANY_OF' | 'OPEN_ANY_OF' | 'AT_LEAST_N' | 'AMBIGUOUS'; atom_id: string | null; children: Expression[]; source_text: string | null; min_count?:number|null; accepted_concept_ids?:string[] }
export interface Clause { id: string; scope?:string|null; requiredness: 'REQUIRED' | 'PREFERRED' | 'RESPONSIBILITY' | 'INFORMATIONAL'; importance: Importance | null; expression: Expression; evidence: Evidence[] }
export interface ReviewItem { id: string; message: string; source_id: string | null; mandatory: boolean; resolved: boolean; details?:Record<string,unknown> }
export interface Interpretation { mentions: Mention[]; requirement_atoms: Atom[]; requirement_clauses: Clause[]; requirement_tree: Expression | null; review_items: ReviewItem[] }
export interface VersionSummary { id: string; version_number: number; status: string; taxonomy_version: string; created_at: string }
export type JDInputContext='AUTO'|'REQUIREMENTS';
export interface JobVersion extends VersionSummary, Interpretation { input_context?:JDInputContext; content_revision: number; job_id: string; source_type: 'TEXT' | 'FILE'; raw_jd_text: string | null; extractor_version: string }
export const configKeys = ['category_weights', 'importance_weights', 'evidence_weights', 'concept_weights', 'role_weights', 'certification_weights', 'education_weights', 'special_rules'] as const;
export type DomainConfig = Record<typeof configKeys[number], Record<string, number>>;
export type StoredConfig = DomainConfig & { version: number; importance_overrides: Record<string, Importance> };
export interface RankingRow { rank: number; application_id: string; candidate_name: string; final_score: number; email?:string; receipt_code?:string|null; submitted_at?:string; recruitment_status?:string; partial_scoring?:boolean; evidence_lower_bound?:boolean; current_submission_id?:string|null; current_version?:number|null; latest_version?:number|null; latest_state?:string; latest_issue?:RankingIssue|null }
export interface RankingIssue {stage:string;code:string;message:string}
export interface RankingIssueRow {application_id:string;candidate_name:string;state:string;latest_submission_status?:SubmissionSummary['processing_status'];latest_submission_id:string|null;latest_version:number|null;issue:RankingIssue|null;result_issue?:string|RankingIssue|null;action:'RETRY'|'RESUBMIT'|'RECOVERY_REQUIRED'|null;current_submission_id?:string|null;current_version?:number|null}
export interface RankingResponse {status:'COMPLETE'|'PARTIAL'|'UNAVAILABLE'|'UPDATING';ranked:RankingRow[];unranked:RankingIssueRow[];latest_issues:RankingIssueRow[];counts:{total:number;ranked:number;unranked:number;ranked_with_latest_issue:number;by_state:Record<string,number>};context?:Record<string,unknown>;message?:string}
export interface Profile { full_name: string; email: string; phone: string; address: string }
export type Score = string | number | null;
export interface RequirementScore { requirement_id: string; path: string; score: Score; children: RequirementScore[]; diagnostics?: string[]; inputs?: Record<string,unknown> }
export interface CategoryScore { category: string; score: Score; effective_weight: Score; diagnostics?: string[] }
export interface Explanation { requirement_id: string; path: string; text: string | null; confidence: number | null; evidence_ids: string[]; diagnostics: string[] }
export interface Support { text: string; requirement_id: string; path: string; evidence_ids: string[]; template_key?: string }
export interface Temporal { warnings?:string[]; employments_bound_kind?:string; relevant_months: Score; relevant_days: Score; complete: boolean; employments: { employment_id: string; start_date: {raw: string} | null; end_date: {raw: string} | null; weighted_months: Score; weighted_days: Score; interval?:{bound_kind?:string;warnings?:string[]}; evidence: Evidence[] }[] }
export interface RequirementMatch {requirement_id:string;status:string;candidate_mention_ids:string[];evidence:Evidence[];children:RequirementMatch[]}
export interface Matching {
  taxonomy_version?:string; jd_extractor_version?:string; cv_extractor_version?:string; matcher_version?:string; active_scoring_config_version?:number;
  job_version_id?: string;
  final_score: Score; overall_confidence: number | null; category_scores: CategoryScore[];
  requirement_scores: {requirement_id: string; score: Score}[];
  strengths: string[]; gaps: string[]; interview_questions: string[];
  scoring_snapshot: { final_score: Score; category_scores: CategoryScore[]; requirement_scores: RequirementScore[]; diagnostics?: string[]; runtime_resolution_policy?: string | null; evidence_lower_bound?:boolean } | null;
  explanation_snapshot: { requirement_explanations: Explanation[]; evidence: {evidence_id: string; evidence: Evidence}[]; strengths: Support[]; gaps: Support[]; interview_questions: Support[]; diagnostics: string[] } | null;
  matching_snapshot: { audit: Record<string, {temporal?: Temporal | null; atom?:Atom|null; required_concept_label?:string|null; expression_type?:string;primary_candidate_mention_id?:string|null;candidate_concept_label?:string|null;taxonomy_relation_type?:string|null;authorities?:Record<string,string>}>; requirement_clauses: Clause[];requirement_matches?:RequirementMatch[] } | null;
}
export interface SubmissionSummary { finalization_pending?:boolean; cv_extraction_id?:string|null; id?:string; receipt_code?:string|null; version_number:number; processing_status:'SUBMITTED'|'PROCESSING'|'PROCESSED'|'FAILED'|'NEEDS_RESUBMISSION'; submitted_at?:string; processed_at?:string|null; processing_error?:{stage:string;code:string;message:string;diagnostics?:string[]}|null }
export interface ApplicationSummary { current_version?:number|null; evidence_lower_bound?:boolean; latest_issue?:RankingIssue|null; ranking_ready?:boolean; recruitment_status?:string; application_id:string; candidate_id:string; candidate_name:string; email:string; job_id:string; job_title:string; current_submission_id:string|null; latest_submission:SubmissionSummary|null; rank:number|null; final_score:number|null }
export interface CVFact {id:string;evidence:Evidence[];position_raw?:string|null;company?:string|null;school?:string|null;start_date?:{raw:string}|null;end_date?:{raw:string}|null;employment_type?:string;degree_mention_id?:string|null;major_mention_id?:string|null;certification_mention_id?:string;language_mention_id?:string;certificate_mention_id?:string|null;score?:number|null;proficiency_text?:string|null;status?:string;assertion?:string}
export interface CVExtraction {mentions:Mention[];employments:CVFact[];educations:CVFact[];certifications:CVFact[];languages:CVFact[]}
export interface CandidateDetail { recruitment_status?:string; candidate_profile: Profile; submitted_profile?: Profile; latest_submission?: SubmissionSummary | null; current_submission: SubmissionSummary | null; matching: Matching | null; cv_extraction?:CVExtraction|null; diagnostics: string[]; parser_warnings?: string[] }
export type AdminResource = 'companies' | 'recruiters' | 'jobs' | 'candidates' | 'applications' | 'taxonomy';
export interface AdminRow { primary_recruiter_id?:string|null; rejection_reason?:string|null; initial_credentials?:{email:string;temporary_password:string}|null; website?:string|null; industry?:string|null; company_size?:string|null; contact_position?:string|null; id: string; phone?:string; job_code?:string|null; public_slug?:string; active_version_id?:string|null; recruitment_status?:string; updated_at?:string; company_code?: string|null; company_name?: string|null; registration_status?: string; tax_number?: string|null; address?: string|null; contact_name?: string; contact_email?: string; contact_phone?: string; registration_note?: string; name?: string; full_name?: string; email?: string; title?: string; company_id?: string; job_id?: string; candidate_id?: string; current_submission_id?: string; version?: string; status?: string; account_status?: User['account_status']; created_at?: string; concept_count?: number; is_default?: boolean; base_version?: string }



export interface CompanyStatistics {registration_status?:string;company_id:string;company_name:string;company_code:string|null;jobs:number;open_jobs:number;recruiters:number;pending_recruiters:number}



export interface PublicJob {
  title:string;slug:string;description:string;company_name?:string|null;
  sections?:{kind:string;items:{text:string;requiredness?:string|null}[]}[];
  metadata?:{label:string;value:string}[];
}
