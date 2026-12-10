"""Source-backed narrow domain cues, retaining ambiguous-name safeguards."""
import pytest
from app.services.taxonomy_normalization import contextual_alias_is_safe

@pytest.mark.parametrize('surface,canonical,text',[
 ('Cypress','Cypress Testing Framework','Ưu tiên có kinh nghiệm về kiểm thử tự động (Selenium, Cypress, Playwright...).'),
 ('Cypress','Cypress Testing Framework','Proven expertise in automation tools and frameworks (e.g., Selenium WebDriver, Cypress, Playwright, TestCafe).'),
 ('Snowflake','Snowflake Data Platform','Snowflake – Cloud data warehouse platform'),
 ('NLP','Natural Language Processing (NLP)','Hiểu biết cơ bản về học máy (ML), xử lý ngôn ngữ tự nhiên (NLP), hoặc có kinh nghiệm triển khai mô hình AI.'),
])
def test_real_technical_source_context(surface,canonical,text):
 a=text.index(surface);assert contextual_alias_is_safe(surface,canonical,text,a,a+len(surface))

@pytest.mark.parametrize('surface,canonical,text',[
 ('Cypress','Cypress Testing Framework','Experience with Cypress tree forestry and wood.'),
 ('Cypress','Cypress Testing Framework','Selenium testing of Cypress tree forestry inventory.'),
 ('Snowflake','Snowflake Data Platform','Knowledge of Snowflake schema and cloud data warehouse design.'),
 ('Snowflake','Snowflake Data Platform','Data Modeling, Star Schema, Snowflake, xử lý SCD.'),
 ('NLP','Natural Language Processing (NLP)','NLP practitioner for therapy and neuro-linguistic coaching.'),
 ('NLP','Natural Language Processing (NLP)','Our NLP department manages logistics.'),
 ('NLP','Natural Language Processing (NLP)','Text processing experience. NLP department manages logistics.'),
])
def test_unrelated_or_conflicting_name_context(surface,canonical,text):
 a=text.index(surface);assert not contextual_alias_is_safe(surface,canonical,text,a,a+len(surface))


@pytest.mark.parametrize('text',['Vue 3 (component, props), Pinia, NuxtJS (cơ bản)',
                                 'Xây dựng giao diện bằng Vue 3 và Pinia','Vue 2, Vuex, Nuxt.js'])
def test_vue_ecosystem_names_anchor_vue(text):
    # 18/11/2026 CV012: NuxtJS/Pinia/Vuex are Vue-only libraries.
    a=text.index('Vue');assert contextual_alias_is_safe('Vue','Vue.js',text,a,a+3)


def test_bare_vue_without_frontend_context_stays_unresolved():
    text='Point de vue client';a=text.index('vue')
    assert not contextual_alias_is_safe('vue','Vue.js',text,a,a+3)
