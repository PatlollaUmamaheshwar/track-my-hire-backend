import numpy as np
from typing import Dict, List, Any, Tuple
from datetime import datetime, timezone
import re

class JobMatchScorer:
    """Explainable job match scoring system"""
    
    def __init__(self):
        # Feature weights (sum to 1.0)
        self.weights = {
            'skills_overlap': 0.30,
            'seniority_match': 0.20,
            'location_compatibility': 0.15,
            'compensation_alignment': 0.15,
            'posting_recency': 0.10,
            'recruiter_responsiveness': 0.10
        }
        
    def calculate_score(
        self,
        candidate_profile: Dict[str, Any],
        job_description: Dict[str, Any],
        application_data: Dict[str, Any] = None
    ) -> Tuple[float, Dict[str, Any]]:
        """
        Calculate job match score with explainable features
        
        Returns:
            Tuple of (score, explanation)
        """
        scores = {}
        explanations = {}
        
        # 1. Skills Overlap
        skills_score, skills_exp = self._score_skills_overlap(
            candidate_profile.get('skills', []),
            job_description.get('required_skills', []),
            job_description.get('preferred_skills', [])
        )
        scores['skills_overlap'] = skills_score
        explanations['skills_overlap'] = skills_exp
        
        # 2. Seniority Match
        seniority_score, seniority_exp = self._score_seniority_match(
            candidate_profile.get('years_experience', 0),
            candidate_profile.get('current_title', ''),
            job_description.get('seniority_level', ''),
            job_description.get('required_experience', 0)
        )
        scores['seniority_match'] = seniority_score
        explanations['seniority_match'] = seniority_exp
        
        # 3. Location Compatibility
        location_score, location_exp = self._score_location_compatibility(
            candidate_profile.get('location', ''),
            candidate_profile.get('remote_preference', ''),
            job_description.get('location', ''),
            job_description.get('remote_policy', 'onsite')
        )
        scores['location_compatibility'] = location_score
        explanations['location_compatibility'] = location_exp
        
        # 4. Compensation Alignment
        comp_score, comp_exp = self._score_compensation_alignment(
            candidate_profile.get('salary_expectation', None),
            job_description.get('salary_min', None),
            job_description.get('salary_max', None)
        )
        scores['compensation_alignment'] = comp_score
        explanations['compensation_alignment'] = comp_exp
        
        # 5. Posting Recency
        recency_score, recency_exp = self._score_posting_recency(
            job_description.get('posted_date', None)
        )
        scores['posting_recency'] = recency_score
        explanations['posting_recency'] = recency_exp
        
        # 6. Recruiter Responsiveness (if available)
        resp_score, resp_exp = self._score_recruiter_responsiveness(
            application_data.get('recruiter_response_times', []) if application_data else []
        )
        scores['recruiter_responsiveness'] = resp_score
        explanations['recruiter_responsiveness'] = resp_exp
        
        # Calculate weighted final score
        final_score = sum(scores[feature] * self.weights[feature] for feature in scores)
        
        # Get top 3 feature attributions
        feature_attributions = {
            feature: scores[feature] * self.weights[feature]
            for feature in scores
        }
        top_features = sorted(
            feature_attributions.items(), 
            key=lambda x: x[1], 
            reverse=True
        )[:3]
        
        explanation = {
            'overall_score': round(final_score, 1),
            'recommendation': self._get_recommendation(final_score),
            'top_features': [
                {
                    'feature': feature,
                    'contribution': round(contribution, 1),
                    'description': explanations[feature]
                }
                for feature, contribution in top_features
            ],
            'all_scores': {k: round(v, 2) for k, v in scores.items()}
        }
        
        return final_score, explanation
    
    def _score_skills_overlap(
        self, 
        candidate_skills: List[str], 
        required_skills: List[str], 
        preferred_skills: List[str]
    ) -> Tuple[float, str]:
        """Score based on skills overlap"""
        if not required_skills and not preferred_skills:
            return 50.0, "No specific skills requirements listed"
            
        candidate_skills_lower = [s.lower().strip() for s in candidate_skills]
        required_lower = [s.lower().strip() for s in required_skills]
        preferred_lower = [s.lower().strip() for s in preferred_skills]
        
        # Required skills match (weighted higher)
        required_matches = len([s for s in required_lower if s in candidate_skills_lower])
        required_score = (required_matches / len(required_lower)) * 70 if required_lower else 35
        
        # Preferred skills match
        preferred_matches = len([s for s in preferred_lower if s in candidate_skills_lower])
        preferred_score = (preferred_matches / len(preferred_lower)) * 30 if preferred_lower else 15
        
        total_score = min(required_score + preferred_score, 100)
        
        explanation = f"Matches {required_matches}/{len(required_lower)} required skills"
        if preferred_lower:
            explanation += f", {preferred_matches}/{len(preferred_lower)} preferred"
            
        return total_score, explanation
    
    def _score_seniority_match(
        self,
        candidate_experience: int,
        candidate_title: str,
        required_seniority: str,
        required_experience: int
    ) -> Tuple[float, str]:
        """Score based on seniority/experience alignment"""
        
        # Title-based seniority mapping
        title_seniority = self._extract_title_seniority(candidate_title)
        required_seniority_level = self._map_seniority_level(required_seniority)
        
        # Experience-based score
        exp_diff = abs(candidate_experience - required_experience) if required_experience else 0
        
        if exp_diff == 0:
            exp_score = 100
        elif exp_diff <= 1:
            exp_score = 85
        elif exp_diff <= 2:
            exp_score = 70
        elif exp_diff <= 3:
            exp_score = 55
        else:
            exp_score = 40
            
        # Title-based adjustment
        title_adjustment = 0
        if title_seniority == required_seniority_level:
            title_adjustment = 15
        elif abs(title_seniority - required_seniority_level) == 1:
            title_adjustment = 5
        else:
            title_adjustment = -10
            
        final_score = min(max(exp_score + title_adjustment, 0), 100)
        
        explanation = f"{candidate_experience} years exp vs {required_experience} required"
        return final_score, explanation
    
    def _extract_title_seniority(self, title: str) -> int:
        """Extract seniority level from job title (1-5 scale)"""
        title_lower = title.lower()
        
        if any(word in title_lower for word in ['intern', 'entry', 'junior', 'jr']):
            return 1
        elif any(word in title_lower for word in ['associate', 'mid', 'level']):
            return 2
        elif any(word in title_lower for word in ['senior', 'sr', 'lead']):
            return 3
        elif any(word in title_lower for word in ['principal', 'staff', 'architect']):
            return 4
        elif any(word in title_lower for word in ['director', 'vp', 'head', 'chief']):
            return 5
        else:
            return 2  # Default to mid-level
    
    def _map_seniority_level(self, seniority: str) -> int:
        """Map seniority string to numeric level"""
        seniority_lower = seniority.lower()
        
        if 'entry' in seniority_lower or 'junior' in seniority_lower:
            return 1
        elif 'mid' in seniority_lower or 'associate' in seniority_lower:
            return 2
        elif 'senior' in seniority_lower:
            return 3
        elif 'lead' in seniority_lower or 'principal' in seniority_lower:
            return 4
        elif 'director' in seniority_lower or 'executive' in seniority_lower:
            return 5
        else:
            return 2
    
    def _score_location_compatibility(
        self,
        candidate_location: str,
        candidate_remote_pref: str,
        job_location: str,
        job_remote_policy: str
    ) -> Tuple[float, str]:
        """Score location and remote work compatibility"""
        
        # Remote work alignment
        if job_remote_policy.lower() == 'remote':
            if candidate_remote_pref.lower() in ['remote', 'flexible']:
                return 100.0, "Perfect remote work alignment"
            else:
                return 80.0, "Remote role, candidate prefers office"
                
        elif job_remote_policy.lower() == 'hybrid':
            if candidate_remote_pref.lower() in ['remote', 'hybrid', 'flexible']:
                # Check geographic proximity for hybrid
                if self._are_locations_compatible(candidate_location, job_location):
                    return 90.0, "Good hybrid alignment with location match"
                else:
                    return 60.0, "Hybrid role but location mismatch"
            else:
                return 75.0, "Hybrid role, candidate location-dependent"
                
        else:  # Onsite
            if self._are_locations_compatible(candidate_location, job_location):
                return 95.0, "Excellent location match for onsite role"
            else:
                return 30.0, "Location mismatch for onsite role"
    
    def _are_locations_compatible(self, loc1: str, loc2: str) -> bool:
        """Check if two locations are compatible (same city/metro area)"""
        if not loc1 or not loc2:
            return False
            
        # Simple keyword matching - in production, use geocoding
        loc1_clean = re.sub(r'[^\w\s]', '', loc1.lower())
        loc2_clean = re.sub(r'[^\w\s]', '', loc2.lower())
        
        # Extract city names (first word usually)
        loc1_words = loc1_clean.split()
        loc2_words = loc2_clean.split()
        
        return any(word in loc2_words for word in loc1_words[:2])
    
    def _score_compensation_alignment(
        self,
        candidate_expectation: int,
        job_min: int,
        job_max: int
    ) -> Tuple[float, str]:
        """Score compensation alignment"""
        
        if not candidate_expectation:
            return 75.0, "No salary expectation provided"
            
        if not job_min and not job_max:
            return 70.0, "No salary range provided by employer"
            
        job_min = job_min or 0
        job_max = job_max or job_min * 1.3  # Estimate if max not provided
        
        if job_min <= candidate_expectation <= job_max:
            return 100.0, f"Salary expectation ${candidate_expectation:,} within range"
        elif candidate_expectation < job_min:
            gap = ((job_min - candidate_expectation) / job_min) * 100
            if gap <= 10:
                return 85.0, f"Slightly below range (${candidate_expectation:,})"
            elif gap <= 20:
                return 70.0, f"Below range but negotiable"
            else:
                return 50.0, f"Significantly below range"
        else:  # Above max
            gap = ((candidate_expectation - job_max) / job_max) * 100
            if gap <= 15:
                return 80.0, f"Slightly above range (${candidate_expectation:,})"
            elif gap <= 25:
                return 65.0, f"Above range but potentially negotiable"
            else:
                return 40.0, f"Significantly above budget"
    
    def _score_posting_recency(self, posted_date: datetime) -> Tuple[float, str]:
        """Score based on job posting recency"""
        if not posted_date:
            return 60.0, "Posting date unknown"
            
        if isinstance(posted_date, str):
            # Parse string date if needed
            try:
                posted_date = datetime.fromisoformat(posted_date.replace('Z', '+00:00'))
            except:
                return 60.0, "Invalid posting date format"
        
        # Ensure posted_date is timezone-aware
        if posted_date.tzinfo is None:
            posted_date = posted_date.replace(tzinfo=timezone.utc)
                
        days_old = (datetime.now(timezone.utc) - posted_date).days
        
        if days_old <= 7:
            return 95.0, f"Fresh posting ({days_old} days)"
        elif days_old <= 14:
            return 85.0, f"Recent posting ({days_old} days)"
        elif days_old <= 30:
            return 70.0, f"Posted {days_old} days ago"
        elif days_old <= 60:
            return 55.0, f"Older posting ({days_old} days)"
        else:
            return 35.0, f"Stale posting ({days_old} days)"
    
    def _score_recruiter_responsiveness(
        self, 
        response_times: List[float]
    ) -> Tuple[float, str]:
        """Score based on recruiter responsiveness"""
        if not response_times:
            return 70.0, "No recruiter interaction yet"
            
        avg_response_hours = np.mean(response_times)
        
        if avg_response_hours <= 24:
            return 95.0, f"Excellent responsiveness ({avg_response_hours:.1f}h avg)"
        elif avg_response_hours <= 48:
            return 85.0, f"Good responsiveness ({avg_response_hours:.1f}h avg)"
        elif avg_response_hours <= 96:
            return 70.0, f"Moderate responsiveness ({avg_response_hours:.1f}h avg)"
        elif avg_response_hours <= 168:  # 1 week
            return 55.0, f"Slow responsiveness ({avg_response_hours:.1f}h avg)"
        else:
            return 35.0, f"Poor responsiveness ({avg_response_hours:.1f}h avg)"
    
    def _get_recommendation(self, score: float) -> str:
        """Get application recommendation based on score"""
        if score >= 65:
            return "Apply"
        elif score >= 45:
            return "Stretch"
        else:
            return "Skip"

# Global scorer instance
job_scorer = JobMatchScorer()