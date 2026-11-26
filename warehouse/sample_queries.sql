-- Sample queries for warehouse/rai.duckdb
-- Run in the DuckDB CLI:  duckdb warehouse/rai.duckdb < warehouse/sample_queries.sql
-- or one at a time from Python: con.sql("...").show()

-- 1. National unemployment trend, ages 15+, by sex
SELECT year,
       max(ur) FILTER (sex = 'All')    AS ur_all,
       max(ur) FILTER (sex = 'Male')   AS ur_male,
       max(ur) FILTER (sex = 'Female') AS ur_female
FROM plfs_india
WHERE age_group = '15+' AND sector = 'All' AND social_group = 'All'
GROUP BY year ORDER BY year;

-- 2. Female labour force participation (15+): the 10 highest states in the latest round
SELECT state_name, lfpr AS female_lfpr
FROM plfs_state
WHERE year = '2023-24' AND age_group = '15+' AND sex = 'Female'
  AND sector = 'All' AND social_group = 'All' AND state_code <> 0
ORDER BY lfpr DESC LIMIT 10;

-- 3. Youth (15-29) unemployment by education level, India, latest round
SELECT education_level, ur, round(labour_force / 1e6, 1) AS labour_force_mn
FROM plfs_india_education
WHERE year = '2023-24' AND age_group = '15-29' AND sex = 'All'
  AND sector = 'All' AND social_group = 'All'
ORDER BY ur DESC;

-- 4. Change in female LFPR (15+) per state, 2017-18 to 2023-24
SELECT state_name,
       max(lfpr) FILTER (year = '2017-18') AS lfpr_2017_18,
       max(lfpr) FILTER (year = '2023-24') AS lfpr_2023_24,
       round(lfpr_2023_24 - lfpr_2017_18, 1) AS change_pts
FROM plfs_state
WHERE age_group = '15+' AND sex = 'Female' AND sector = 'All'
  AND social_group = 'All' AND state_code <> 0
GROUP BY state_name
HAVING lfpr_2017_18 IS NOT NULL
ORDER BY change_pts DESC LIMIT 10;

-- 5. Share of enrolment in private unaided schools, by state (summing leaf rows)
SELECT state_name,
       sum(enrolment_total) AS enrolment,
       round(100 * sum(enrolment_total) FILTER (management = 'Private Unaided') / sum(enrolment_total), 1) AS private_unaided_pct
FROM v_udise_state_leaf
GROUP BY state_name
ORDER BY private_unaided_pct DESC LIMIT 10;

-- 6. Pupil-teacher ratio by management type, rural vs urban, India
SELECT management,
       max(pupil_teacher_ratio) FILTER (sector = 'Rural') AS ptr_rural,
       max(pupil_teacher_ratio) FILTER (sector = 'Urban') AS ptr_urban
FROM v_udise_state
WHERE state_code = 0 AND school_type = 'All' AND management <> 'All'
GROUP BY management ORDER BY ptr_rural DESC;

-- 7. Cross-source: states with high youth unemployment next to their school capacity
WITH youth AS (
  SELECT state_code, ur AS youth_ur
  FROM v_plfs_by_state_code
  WHERE year = '2023-24' AND age_group = '15-29' AND sex = 'All'
    AND sector = 'All' AND social_group = 'All'
)
SELECT s.state_name, y.youth_ur, s.pupil_teacher_ratio, s.students_per_school
FROM v_state_labour_and_schools s
JOIN youth y USING (state_code)
WHERE s.sector = 'All' AND s.state_code <> 0
ORDER BY y.youth_ur DESC LIMIT 10;

-- 8. Check: state leaf rows add back up to the national total
SELECT year,
       round(sum(l.total_population) / 1e6, 1) AS sum_of_states_mn,
       round(any_value(n.total_population) / 1e6, 1) AS national_mn
FROM v_plfs_state_leaf l
JOIN (SELECT year, total_population FROM plfs_india
      WHERE age_group = 'All' AND sector = 'All' AND sex = 'All' AND social_group = 'All') n USING (year)
WHERE l.age_group = 'All'
GROUP BY year ORDER BY year;
